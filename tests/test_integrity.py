import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "annotation_app"))

import integrity as ig  # noqa: E402


def telemetry(active_s=300, paste=0, insert=0, gt_keys=900, gt_len=1000, hidden=0):
    return {
        "active_ms": active_s * 1000, "wall_ms": active_s * 1100,
        "hidden_count": hidden, "hidden_ms": 0, "blur_count": 0,
        "fields": {"ground_truth": {"keys": gt_keys, "paste_blocked": paste,
                                    "paste_allowed": 0, "max_insert": insert, "len": gt_len}},
    }


def record(rid, annotator="A", state="NSW", words=150, **kw):
    return {"id": rid, "annotator_name": annotator, "state": state,
            "ground_truth": " ".join(["w"] * words),
            "timestamp": "2026-01-01T10:00:00", "started_at": "2026-01-01T09:00:00",
            "integrity": telemetry(**kw)}


def test_sanitise_rejects_garbage_and_clamps():
    assert ig.sanitise_telemetry("not json") == {}
    assert ig.sanitise_telemetry("") == {}
    assert ig.sanitise_telemetry([1, 2]) == {}
    clean = ig.sanitise_telemetry({"active_ms": -5, "wall_ms": 10**15, "fields": {
        "bad name!": {"keys": 5}, "ground_truth": {"keys": "7", "paste_blocked": 2}}})
    assert clean["active_ms"] == 0
    assert clean["wall_ms"] <= 14 * 24 * 3600 * 1000
    assert list(clean["fields"]) == ["ground_truth"]
    assert clean["fields"]["ground_truth"]["keys"] == 7


def test_merge_adds_counters_and_keeps_max_insert():
    a = ig.sanitise_telemetry(telemetry(active_s=100, paste=1, insert=40, gt_keys=10, gt_len=50))
    b = ig.sanitise_telemetry(telemetry(active_s=50, paste=2, insert=10, gt_keys=5, gt_len=80))
    m = ig.merge_integrity(a, b)
    gt = m["fields"]["ground_truth"]
    assert m["active_ms"] == 150_000
    assert gt["paste_blocked"] == 3 and gt["keys"] == 15
    assert gt["max_insert"] == 40
    assert gt["len"] == 80
    assert ig.merge_integrity({}, {}) == {}
    assert ig.merge_integrity(None, a)["active_ms"] == 100_000


def test_modified_z_scores_flags_the_odd_one_out():
    zs = ig.modified_z_scores([5.0, 5.1, 4.9, 5.2, 5.0, 1.0])
    assert zs[-1] < -3.5
    assert all(abs(z) < 3.5 for z in zs[:-1])
    assert ig.modified_z_scores([3, 3, 3]) == [0.0, 0.0, 0.0]


def test_stats_flag_fast_pasted_item_and_leave_normal_ones():
    records = [record(f"ok{i}", active_s=280 + i * 10) for i in range(6)]
    records.append(record("bad", active_s=15, paste=5, insert=120, gt_keys=20))
    stats = ig.build_integrity_stats(records)
    flagged_ids = {row["id"] for row in stats["flagged_items"]}
    assert flagged_ids == {"bad"}
    reasons = " ".join(stats["flagged_items"][0]["reasons"])
    assert "paste" in reasons and "insertion" in reasons and "words per active minute" in reasons
    assert stats["totals"]["with_telemetry"] == 7


def test_records_without_telemetry_are_never_flagged_and_export_blank():
    legacy = {"id": "old", "annotator_name": "A", "state": "NSW", "ground_truth": "x"}
    stats = ig.build_integrity_stats([legacy])
    assert stats["totals"]["with_telemetry"] == 0 and stats["flagged_items"] == []
    assert ig.csv_columns(legacy) == ["", "", "", ""]


def test_csv_columns_for_tracked_record():
    cols = ig.csv_columns(record("r", active_s=120, paste=1))
    assert cols[0] == 120 and cols[2] == 1 and len(cols) == 4
