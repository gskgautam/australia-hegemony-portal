"""
Annotation integrity helpers.

Pure functions with no dependency on config.py, so they can be unit tested without the
secrets file. They handle the counts and times that static/integrity.js collects
(never typed or pasted text), merge them across saves, and build the admin dashboard data.
"""
import json
import math
import re
from datetime import datetime
from statistics import median

DEFAULT_THRESHOLDS = {
    "mad_z": 3.5,                  # modified z-score above which a time is an outlier
    "min_group_size": 5,           # smallest cohort used for outlier statistics
    "max_words_per_active_min": 60,
    "max_paste_attempts": 3,
    "big_insert_chars": 30,
    "min_keys_per_char": 0.5,
    "min_chars_for_keys_check": 200,
    "min_active_seconds_for_wpm": 10,
}

_SUM_KEYS = ("active_ms", "wall_ms", "hidden_count", "hidden_ms", "blur_count")
_FIELD_SUM_KEYS = ("keys", "paste_blocked", "paste_allowed")
_FIELD_NAME_RE = re.compile(r"^[A-Za-z0-9_\-]{1,80}$")
_MAX_MS = 14 * 24 * 3600 * 1000      # two weeks
_MAX_COUNT = 10_000_000
_MAX_FIELDS = 60


def _clamp_int(value, upper):
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return 0
    return max(0, min(number, upper))


def empty_integrity():
    return {key: 0 for key in _SUM_KEYS} | {"fields": {}}


def sanitise_telemetry(raw):
    """Parse and clamp telemetry from the browser. Returns {} when absent or invalid."""
    if not raw:
        return {}
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return {}
    if not isinstance(raw, dict):
        return {}

    clean = empty_integrity()
    for key in ("active_ms", "wall_ms", "hidden_ms"):
        clean[key] = _clamp_int(raw.get(key), _MAX_MS)
    for key in ("hidden_count", "blur_count"):
        clean[key] = _clamp_int(raw.get(key), _MAX_COUNT)

    fields = raw.get("fields")
    if isinstance(fields, dict):
        for name, stats in list(fields.items())[:_MAX_FIELDS]:
            if not isinstance(name, str) or not _FIELD_NAME_RE.match(name) or not isinstance(stats, dict):
                continue
            clean["fields"][name] = {
                "keys": _clamp_int(stats.get("keys"), _MAX_COUNT),
                "paste_blocked": _clamp_int(stats.get("paste_blocked"), _MAX_COUNT),
                "paste_allowed": _clamp_int(stats.get("paste_allowed"), _MAX_COUNT),
                "max_insert": _clamp_int(stats.get("max_insert"), _MAX_COUNT),
                "len": _clamp_int(stats.get("len"), _MAX_COUNT),
            }
    return clean


def merge_integrity(old, new):
    """Add the counters in `new` to those in `old` (both already sanitised or empty)."""
    old = old if isinstance(old, dict) and old else {}
    new = new if isinstance(new, dict) and new else {}
    if not old and not new:
        return {}

    merged = empty_integrity()
    for key in _SUM_KEYS:
        merged[key] = _clamp_int((old.get(key) or 0) + (new.get(key) or 0), _MAX_MS if key.endswith("_ms") else _MAX_COUNT)

    names = set((old.get("fields") or {}).keys()) | set((new.get("fields") or {}).keys())
    for name in names:
        a = (old.get("fields") or {}).get(name) or {}
        b = (new.get("fields") or {}).get(name) or {}
        entry = {key: _clamp_int((a.get(key) or 0) + (b.get(key) or 0), _MAX_COUNT) for key in _FIELD_SUM_KEYS}
        entry["max_insert"] = max(a.get("max_insert") or 0, b.get("max_insert") or 0)
        # Length is a snapshot, so the newest value wins when it exists.
        entry["len"] = b.get("len") or a.get("len") or 0
        merged["fields"][name] = entry
    return merged


# ----------------------------------------------------------------- summaries
def _word_count(text):
    return len(str(text or "").split())


def _parse_dt(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def record_wall_seconds(record):
    start = _parse_dt(record.get("started_at"))
    end = _parse_dt(record.get("confirmed_at")) or _parse_dt(record.get("timestamp"))
    if start and end and end >= start:
        return int((end - start).total_seconds())
    return None


def summarise_record(record):
    """Reduce one record to the numbers shown on the dashboard. None means no telemetry."""
    integrity = record.get("integrity") or {}
    has_telemetry = bool(integrity)
    fields = integrity.get("fields") or {}

    paste_blocked = sum(f.get("paste_blocked", 0) for f in fields.values())
    paste_allowed = sum(f.get("paste_allowed", 0) for f in fields.values())
    max_insert = max([f.get("max_insert", 0) for f in fields.values()] or [0])
    active_seconds = round((integrity.get("active_ms") or 0) / 1000)
    ground_truth = record.get("ground_truth") or ""
    words = _word_count(ground_truth)
    gt_field = fields.get("ground_truth") or {}
    gt_chars = gt_field.get("len") or len(ground_truth)
    gt_keys = gt_field.get("keys", 0)

    words_per_active_min = None
    if active_seconds > 0 and words:
        words_per_active_min = round(words / (active_seconds / 60), 1)

    return {
        "id": record.get("id", ""),
        "annotator": record.get("annotator_name", "") or "Unknown",
        "state": record.get("state", "") or "Unknown",
        "has_telemetry": has_telemetry,
        "active_seconds": active_seconds,
        "wall_seconds": record_wall_seconds(record),
        "ground_truth_words": words,
        "words_per_active_min": words_per_active_min,
        "paste_blocked": paste_blocked,
        "paste_allowed": paste_allowed,
        "max_insert": max_insert,
        "hidden_count": integrity.get("hidden_count", 0),
        "blur_count": integrity.get("blur_count", 0),
        "gt_keys_per_char": round(gt_keys / gt_chars, 2) if gt_chars else None,
        "gt_chars": gt_chars,
    }


# ------------------------------------------------------------------- outliers
def modified_z_scores(values):
    """Iglewicz-Hoaglin modified z-scores: 0.6745 * (x - median) / MAD."""
    if not values:
        return []
    mid = median(values)
    mad = median([abs(v - mid) for v in values])
    if mad == 0:
        return [0.0 for _ in values]
    return [0.6745 * (v - mid) / mad for v in values]


def _log_seconds(value):
    return math.log(max(value, 1))


def flag_time_outliers(summaries, thresholds):
    """Return {record_id: z} for items whose active time is unusually short or long.

    The cohort is the annotator's own items when there are enough of them, otherwise
    everyone in the same state, otherwise everyone.
    """
    scored = [s for s in summaries if s["has_telemetry"] and s["active_seconds"] > 0]
    minimum = thresholds["min_group_size"]
    by_annotator, by_state = {}, {}
    for s in scored:
        by_annotator.setdefault(s["annotator"], []).append(s)
        by_state.setdefault(s["state"], []).append(s)

    result = {}
    for s in scored:
        cohort = by_annotator[s["annotator"]]
        if len(cohort) < minimum:
            cohort = by_state[s["state"]]
        if len(cohort) < minimum:
            cohort = scored
        if len(cohort) < minimum:
            continue
        values = [_log_seconds(c["active_seconds"]) for c in cohort]
        z_by_id = dict(zip([c["id"] for c in cohort], modified_z_scores(values)))
        result[s["id"]] = z_by_id.get(s["id"], 0.0)
    return result


def item_flags(summary, outlier_z, thresholds):
    """Human-readable reasons an item deserves a look. Flags prioritise review only."""
    if not summary["has_telemetry"]:
        return []
    reasons = []
    if outlier_z is not None and abs(outlier_z) > thresholds["mad_z"]:
        direction = "much faster" if outlier_z < 0 else "much slower"
        reasons.append(f"Active time {direction} than usual (z={outlier_z:.1f})")
    wpm = summary["words_per_active_min"]
    if (wpm is not None
            and summary["active_seconds"] >= thresholds["min_active_seconds_for_wpm"]
            and wpm > thresholds["max_words_per_active_min"]):
        reasons.append(f"Ground truth written at {wpm:.0f} words per active minute")
    if summary["paste_blocked"] >= thresholds["max_paste_attempts"]:
        reasons.append(f"{summary['paste_blocked']} blocked paste attempts")
    if summary["max_insert"] >= thresholds["big_insert_chars"]:
        reasons.append(f"Single insertion of {summary['max_insert']} characters")
    kpc = summary["gt_keys_per_char"]
    if (kpc is not None
            and summary["gt_chars"] >= thresholds["min_chars_for_keys_check"]
            and kpc < thresholds["min_keys_per_char"]):
        reasons.append(f"Ground truth has only {kpc} keystrokes per character")
    return reasons


# ------------------------------------------------------------- dashboard data
def _acceptance(value):
    clean = str(value or "").strip().casefold().replace(" ", "_")
    if not clean:
        return "pending"
    if clean in {"yes", "accepted", "approved", "true", "1"}:
        return "accepted"
    if "restruct" in clean:
        return "needs_restructuring"
    return "rejected"


def _median_or_none(values):
    values = [v for v in values if v is not None]
    return round(median(values), 1) if values else None


def build_integrity_stats(records, iaa_reviews=None, thresholds=None):
    thresholds = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
    summaries = [summarise_record(r) for r in records]
    outliers = flag_time_outliers(summaries, thresholds)

    flagged = []
    flags_by_id = {}
    for s in summaries:
        reasons = item_flags(s, outliers.get(s["id"]), thresholds)
        flags_by_id[s["id"]] = reasons
        if reasons:
            flagged.append({
                "id": s["id"],
                "annotator": s["annotator"],
                "state": s["state"],
                "active_seconds": s["active_seconds"],
                "reasons": reasons,
            })
    flagged.sort(key=lambda row: (-len(row["reasons"]), row["annotator"].casefold()))

    records_by_id = {r.get("id"): r for r in records}
    groups = {}
    for s in summaries:
        key = (s["state"], s["annotator"])
        groups.setdefault(key, []).append(s)

    annotators = []
    for (state, name), items in groups.items():
        tracked = [i for i in items if i["has_telemetry"]]
        statuses = [_acceptance(records_by_id[i["id"]].get("isAccept")) for i in items]
        reviewed = [st for st in statuses if st != "pending"]
        annotators.append({
            "state": state,
            "annotator": name,
            "items": len(items),
            "items_with_telemetry": len(tracked),
            "median_active_minutes": _median_or_none([i["active_seconds"] / 60 for i in tracked]),
            "median_wall_minutes": _median_or_none(
                [i["wall_seconds"] / 60 for i in tracked if i["wall_seconds"] is not None]),
            "median_words_per_active_min": _median_or_none([i["words_per_active_min"] for i in tracked]),
            "paste_blocked_per_item": round(sum(i["paste_blocked"] for i in tracked) / len(tracked), 2) if tracked else None,
            "largest_insert": max([i["max_insert"] for i in tracked] or [0]),
            "tab_hidden_per_item": round(sum(i["hidden_count"] for i in tracked) / len(tracked), 1) if tracked else None,
            "flagged_items": sum(1 for i in items if flags_by_id.get(i["id"])),
            "accepted": statuses.count("accepted"),
            "needs_restructuring": statuses.count("needs_restructuring"),
            "rejected": statuses.count("rejected"),
            "acceptance_rate": round(statuses.count("accepted") / len(reviewed), 2) if reviewed else None,
        })
    annotators.sort(key=lambda row: (row["state"].casefold(), row["annotator"].casefold()))

    scatter = [
        {"id": s["id"], "annotator": s["annotator"], "state": s["state"],
         "x": s["ground_truth_words"], "y": round(s["active_seconds"] / 60, 2)}
        for s in summaries if s["has_telemetry"] and s["ground_truth_words"]
    ]

    return {
        "thresholds": thresholds,
        "totals": {
            "annotations": len(summaries),
            "with_telemetry": sum(1 for s in summaries if s["has_telemetry"]),
            "flagged": len(flagged),
        },
        "annotators": annotators,
        "flagged_items": flagged[:200],
        "scatter": scatter,
        "peer_reviewers": _peer_review_stats(iaa_reviews or []),
    }


def _peer_review_stats(reviews):
    """Per reviewer: how many reviews, typical active time, paste attempts, and scores given."""
    groups = {}
    for row in reviews:
        if not row.get("completed"):
            continue
        key = (row.get("reviewer_state") or "Unknown", row.get("reviewer_name") or "Unknown")
        groups.setdefault(key, []).append(row)

    result = []
    for (state, name), rows in groups.items():
        active = [r.get("review_active_seconds") for r in rows if r.get("review_active_seconds") is not None]
        pastes = [r.get("review_paste_attempts") for r in rows if r.get("review_paste_attempts") is not None]
        result.append({
            "state": state,
            "reviewer": name,
            "reviews": len(rows),
            "median_active_minutes": _median_or_none([a / 60 for a in active]),
            "paste_blocked_per_review": round(sum(pastes) / len(pastes), 2) if pastes else None,
        })
    result.sort(key=lambda row: (row["state"].casefold(), row["reviewer"].casefold()))
    return result


def csv_columns(record):
    """The four CSV values appended to each annotation row."""
    summary = summarise_record(record)
    if not summary["has_telemetry"]:
        return ["", "", "", ""]
    wall = summary["wall_seconds"]
    flags = item_flags(summary, None, DEFAULT_THRESHOLDS)
    return [
        summary["active_seconds"],
        "" if wall is None else wall,
        summary["paste_blocked"],
        "; ".join(flags),
    ]
