/*
 * Annotation integrity guard.
 *
 * What it does, on forms marked  data-integrity-token="<token>":
 *   1. Blocks paste / drop of text that did not come from inside this portal.
 *      Text copied from the portal itself (for example a model output) still pastes.
 *   2. Counts (never stores) pastes, keystrokes and the largest single insertion per field.
 *   3. Measures active time (tab visible + window focused + recent activity) and
 *      tab-hidden / blur counts.
 *   4. Writes the totals as JSON into a hidden input named "integrity_json".
 *
 * Optional form attributes:
 *   data-integrity-mode="block-only"            only block paste, collect nothing
 *   data-integrity-clear-on-submit="true"       forget counters when the form is submitted
 *
 * Only counts and times are recorded. Typed or pasted text is never read or sent.
 */
(function () {
  "use strict";

  var IDLE_MS = 60 * 1000;
  var TICK_MS = 1000;
  var SAVE_EVERY_MS = 5000;
  var STORAGE_PREFIX = "integrity:";
  var NOTICE_TEXT = "Pasting text from outside this portal is not allowed. Please write it in your own words.";

  var form = document.querySelector("form[data-integrity-token]");
  if (!form) {
    return;
  }

  var token = form.getAttribute("data-integrity-token") || "default";
  var blockOnly = form.getAttribute("data-integrity-mode") === "block-only";
  var clearOnSubmit = form.getAttribute("data-integrity-clear-on-submit") === "true";
  var storageKey = STORAGE_PREFIX + token;
  var hiddenInput = form.querySelector('input[name="integrity_json"]');

  // ---------------------------------------------------------------- state
  function emptyState() {
    return {
      active_ms: 0,
      wall_ms: 0,
      hidden_count: 0,
      hidden_ms: 0,
      blur_count: 0,
      fields: {}
    };
  }

  function loadState() {
    try {
      var raw = window.sessionStorage.getItem(storageKey);
      if (raw) {
        var parsed = JSON.parse(raw);
        if (parsed && typeof parsed === "object") {
          var base = emptyState();
          Object.keys(base).forEach(function (key) {
            if (parsed[key] !== undefined) {
              base[key] = parsed[key];
            }
          });
          return base;
        }
      }
    } catch (err) { /* sessionStorage can be unavailable */ }
    return emptyState();
  }

  var state = loadState();

  function saveState() {
    try {
      window.sessionStorage.setItem(storageKey, JSON.stringify(state));
    } catch (err) { /* ignore */ }
  }

  function clearState() {
    state = emptyState();
    try {
      window.sessionStorage.removeItem(storageKey);
    } catch (err) { /* ignore */ }
  }

  function fieldStats(name) {
    if (!state.fields[name]) {
      state.fields[name] = { keys: 0, paste_blocked: 0, paste_allowed: 0, max_insert: 0, len: 0 };
    }
    return state.fields[name];
  }

  // ------------------------------------------------- guarded field selection
  function isGuardedField(el) {
    if (!el || !el.tagName) {
      return false;
    }
    var tag = el.tagName.toLowerCase();
    if (tag !== "textarea" && !(tag === "input" && (el.type === "text" || el.type === "search" || el.type === ""))) {
      return false;
    }
    if (el.readOnly || el.disabled || el.getAttribute("aria-hidden") === "true") {
      return false;
    }
    if (!form.contains(el)) {
      return false;
    }
    return !!(el.name || el.id);
  }

  function fieldName(el) {
    return (el.name || el.id || "field").replace(/[^A-Za-z0-9_\-]/g, "_").slice(0, 80);
  }

  // ------------------------------------------------------ internal clipboard
  // Text that was copied, cut or dragged from inside the portal. Pasting exactly this
  // text is allowed, anything else is treated as coming from outside.
  var internalText = "";

  function normalise(text) {
    return String(text || "").replace(/\r\n/g, "\n").trim();
  }

  function selectedText() {
    var active = document.activeElement;
    if (active && typeof active.selectionStart === "number" && typeof active.value === "string") {
      return active.value.substring(active.selectionStart, active.selectionEnd);
    }
    var selection = window.getSelection ? window.getSelection() : null;
    return selection ? selection.toString() : "";
  }

  function rememberInternalSelection() {
    var text = normalise(selectedText());
    if (text) {
      internalText = text;
    }
  }

  document.addEventListener("copy", rememberInternalSelection, true);
  document.addEventListener("cut", rememberInternalSelection, true);
  document.addEventListener("dragstart", rememberInternalSelection, true);

  function isInternal(dataTransfer) {
    if (!dataTransfer || !internalText) {
      return false;
    }
    return normalise(dataTransfer.getData("text/plain")) === internalText;
  }

  // ----------------------------------------------------------------- notice
  var noticeEl = null;
  var noticeTimer = null;

  function showNotice() {
    if (!noticeEl) {
      noticeEl = document.createElement("div");
      noticeEl.setAttribute("role", "alert");
      noticeEl.style.cssText = "position:fixed;left:50%;bottom:24px;transform:translateX(-50%);" +
        "max-width:90vw;padding:10px 16px;border-radius:6px;background:#8a1c1c;color:#fff;" +
        "font-size:14px;z-index:99999;box-shadow:0 2px 8px rgba(0,0,0,.3);";
      noticeEl.textContent = NOTICE_TEXT;
      document.body.appendChild(noticeEl);
    }
    noticeEl.style.display = "block";
    window.clearTimeout(noticeTimer);
    noticeTimer = window.setTimeout(function () {
      noticeEl.style.display = "none";
    }, 4000);
  }

  // ------------------------------------------------------- paste / drop guard
  var approved = new WeakSet();

  function decide(event, target, dataTransfer) {
    var allowed = isInternal(dataTransfer);
    if (!blockOnly) {
      var stats = fieldStats(fieldName(target));
      if (allowed) {
        stats.paste_allowed += 1;
      } else {
        stats.paste_blocked += 1;
      }
    }
    if (allowed) {
      approved.add(target);
      target.__integritySkipInsert = true;
      return;
    }
    event.preventDefault();
    showNotice();
  }

  form.addEventListener("paste", function (event) {
    if (isGuardedField(event.target)) {
      decide(event, event.target, event.clipboardData);
    }
  }, true);

  form.addEventListener("drop", function (event) {
    if (isGuardedField(event.target)) {
      decide(event, event.target, event.dataTransfer);
    }
  }, true);

  // Safety net: some paths (context menu, other input methods) only surface as beforeinput.
  form.addEventListener("beforeinput", function (event) {
    var target = event.target;
    if (!isGuardedField(target)) {
      return;
    }
    if (event.inputType !== "insertFromPaste" && event.inputType !== "insertFromDrop") {
      return;
    }
    if (approved.has(target)) {
      approved.delete(target);
      return;
    }
    decide(event, target, event.dataTransfer);
  }, true);

  if (blockOnly) {
    return;
  }

  // ---------------------------------------------------------------- activity
  var lastActivity = Date.now();
  var pageStart = Date.now();
  var hiddenSince = null;

  function markActivity() {
    lastActivity = Date.now();
  }

  ["keydown", "pointerdown", "pointermove", "scroll", "wheel", "touchstart"].forEach(function (name) {
    window.addEventListener(name, markActivity, { passive: true, capture: true });
  });

  form.addEventListener("keydown", function (event) {
    var target = event.target;
    if (!isGuardedField(target)) {
      return;
    }
    var key = event.key || "";
    if (key.length === 1 || key === "Backspace" || key === "Delete" || key === "Enter") {
      fieldStats(fieldName(target)).keys += 1;
    }
  }, true);

  var lastValues = new WeakMap();

  form.addEventListener("focusin", function (event) {
    if (isGuardedField(event.target)) {
      lastValues.set(event.target, event.target.value.length);
    }
  }, true);

  form.addEventListener("input", function (event) {
    var target = event.target;
    if (!isGuardedField(target)) {
      return;
    }
    var stats = fieldStats(fieldName(target));
    var before = lastValues.has(target) ? lastValues.get(target) : target.value.length;
    var after = target.value.length;
    lastValues.set(target, after);
    stats.len = after;

    if (target.__integritySkipInsert) {
      target.__integritySkipInsert = false;
      return;
    }
    if (event.inputType === "insertCompositionText") {
      return;
    }
    var inserted = after - before;
    if (inserted > stats.max_insert) {
      stats.max_insert = inserted;
    }
  }, true);

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") {
      state.hidden_count += 1;
      hiddenSince = Date.now();
      saveState();
    } else if (hiddenSince !== null) {
      state.hidden_ms += Date.now() - hiddenSince;
      hiddenSince = null;
    }
  });

  window.addEventListener("blur", function () {
    state.blur_count += 1;
  });

  window.addEventListener("focus", markActivity);

  window.setInterval(function () {
    state.wall_ms += TICK_MS;
    var visible = document.visibilityState === "visible";
    var focused = typeof document.hasFocus === "function" ? document.hasFocus() : true;
    if (visible && focused && Date.now() - lastActivity < IDLE_MS) {
      state.active_ms += TICK_MS;
    }
  }, TICK_MS);

  window.setInterval(saveState, SAVE_EVERY_MS);
  window.addEventListener("pagehide", saveState);

  // ------------------------------------------------------------------ output
  function refreshFieldLengths() {
    form.querySelectorAll("textarea, input[type=text]").forEach(function (el) {
      if (isGuardedField(el)) {
        fieldStats(fieldName(el)).len = el.value.length;
      }
    });
  }

  function snapshot() {
    refreshFieldLengths();
    return JSON.parse(JSON.stringify(state));
  }

  function sync() {
    var snap = snapshot();
    if (hiddenInput) {
      hiddenInput.value = JSON.stringify(snap);
    }
    saveState();
    return snap;
  }

  // Remove what has already been delivered to the server (the snapshot that was sent),
  // keeping anything counted since then.
  function reset(sent) {
    if (!sent) {
      clearState();
      return;
    }
    ["active_ms", "wall_ms", "hidden_count", "hidden_ms", "blur_count"].forEach(function (key) {
      state[key] = Math.max(0, (state[key] || 0) - (sent[key] || 0));
    });
    Object.keys(sent.fields || {}).forEach(function (name) {
      var current = fieldStats(name);
      var delivered = sent.fields[name];
      current.keys = Math.max(0, current.keys - (delivered.keys || 0));
      current.paste_blocked = Math.max(0, current.paste_blocked - (delivered.paste_blocked || 0));
      current.paste_allowed = Math.max(0, current.paste_allowed - (delivered.paste_allowed || 0));
      current.max_insert = 0;
    });
    saveState();
    if (hiddenInput) {
      hiddenInput.value = "";
    }
  }

  form.addEventListener("submit", function () {
    sync();
    if (clearOnSubmit) {
      clearState();
    }
  });

  window.Integrity = { sync: sync, reset: reset, clear: clearState };
  void pageStart;
})();
