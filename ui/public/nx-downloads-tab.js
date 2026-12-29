/* NX-AI Downloads tab controls: Pause / Resume / Retry, per-download speed limit,
   and Max concurrent downloads. Enhances the native React Downloads view in place. */
(function () {
  if (window.__nxDlControls) return;
  window.__nxDlControls = true;

  var LIMITS = [
    [0, "Unlimited"],
    [512000, "500 KB/s"],
    [1048576, "1 MB/s"],
    [2097152, "2 MB/s"],
    [5242880, "5 MB/s"],
    [10485760, "10 MB/s"]
  ];
  var state = { downloads: [], max: 2 };
  var busy = {};

  function css() {
    if (document.getElementById("nx-dlc-style")) return;
    var s = document.createElement("style");
    s.id = "nx-dlc-style";
    s.textContent =
      ".nx-dlc-row{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:10px;padding-top:8px;border-top:1px solid rgba(255,255,255,.06)}" +
      ".nx-dlc-btn{display:inline-flex;align-items:center;gap:4px;padding:3px 9px;border-radius:8px;border:1px solid rgba(255,255,255,.14);background:#141414;color:#e5e5e5;font-size:11px;font-weight:500;cursor:pointer;line-height:1.4}" +
      ".nx-dlc-btn:hover{background:#1f1f1f}" +
      ".nx-dlc-btn:disabled{opacity:.5;cursor:default}" +
      ".nx-dlc-btn.resume{border-color:rgba(16,185,129,.45);color:#6ee7b7}" +
      ".nx-dlc-btn.retry{border-color:rgba(245,158,11,.45);color:#fcd34d}" +
      ".nx-dlc-btn.pause{border-color:rgba(56,189,248,.4);color:#7dd3fc}" +
      ".nx-dlc-sel{padding:3px 6px;border-radius:8px;border:1px solid rgba(255,255,255,.14);background:#0a0a0a;color:#e5e5e5;font-size:11px;max-width:130px}" +
      ".nx-dlc-lbl{font-size:10px;color:#8a8a8a;text-transform:uppercase;letter-spacing:.06em;font-weight:600}" +
      ".nx-dlc-badge{display:inline-flex;align-items:center;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;background:rgba(168,85,247,.16);color:#d8b4fe}" +
      ".nx-dlc-hdr{display:inline-flex;align-items:center;gap:6px;padding:4px 8px;border-radius:12px;border:1px solid rgba(255,255,255,.12);background:#0f0f0f}" +
      ".nx-dlc-msg{font-size:10px;color:#f87171}" +
      "html:not(.dark) .nx-dlc-btn,html:not(.dark) .nx-dlc-sel{background:#fff;color:#111;border-color:rgba(0,0,0,.15)}" +
      "html:not(.dark) .nx-dlc-hdr{background:#fff;border-color:rgba(0,0,0,.12)}";
    document.head.appendChild(s);
  }

  function api(path, body) {
    return fetch(path, {
      method: body ? "POST" : "GET",
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store"
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        if (!r.ok) throw new Error(j.error || ("HTTP " + r.status));
        return j;
      });
    });
  }

  function refresh() {
    return api("/api/downloads").then(function (j) {
      state.downloads = Array.isArray(j.downloads) ? j.downloads : [];
      if (typeof j.max_concurrent === "number") state.max = j.max_concurrent;
      render();
    }).catch(function () {});
  }

  function view() {
    var els = document.querySelectorAll('[data-nx-native-downloads="1"]');
    for (var i = 0; i < els.length; i++) {
      if (els[i].querySelector(".grid") && /Total Files/.test(els[i].textContent || "")) return els[i];
    }
    return null;
  }

  function cards(v) {
    var out = [];
    var list = v.querySelector(":scope > .space-y-2\\.5") || null;
    var nodes = list ? list.children : [];
    for (var i = 0; i < nodes.length; i++) {
      var nameEl = nodes[i].querySelector("span.font-mono");
      if (nameEl) out.push({ el: nodes[i], name: (nameEl.textContent || "").trim() });
    }
    return out;
  }

  function findJob(name) {
    var n = name.toLowerCase();
    for (var i = 0; i < state.downloads.length; i++) {
      var d = state.downloads[i];
      if (String(d.basename || d.filename || "").toLowerCase() === n) return d;
    }
    return null;
  }

  function parseCustom(txt) {
    var m = String(txt || "").trim().toLowerCase().match(/^(\d+(?:\.\d+)?)\s*(k|kb|kb\/s|m|mb|mb\/s)?$/);
    if (!m) return null;
    var n = parseFloat(m[1]);
    var u = m[2] || "k";
    return Math.round(n * (u.charAt(0) === "m" ? 1048576 : 1024));
  }

  function limitSelect(job) {
    var sel = document.createElement("select");
    sel.className = "nx-dlc-sel";
    sel.title = "Speed limit for this download only";
    var cur = Number(job.speed_limit_bps);
    if (!isFinite(cur) || cur < 0) cur = 0; // default Unlimited
    var known = false;
    LIMITS.forEach(function (l) {
      var o = document.createElement("option");
      o.value = String(l[0]);
      o.textContent = l[1];
      if (l[0] === cur) { o.selected = true; known = true; }
      sel.appendChild(o);
    });
    if (!known) {
      var o = document.createElement("option");
      o.value = String(cur);
      o.textContent = "Custom: " + (job.speed_limit_label || (cur + " B/s"));
      o.selected = true;
      sel.appendChild(o);
    }
    var c = document.createElement("option");
    c.value = "custom";
    c.textContent = "Custom…";
    sel.appendChild(c);
    sel.dataset.cur = String(cur);
    sel.addEventListener("change", function () {
      var v = sel.value;
      if (v === "custom") {
        var txt = window.prompt("Custom speed limit for this download (e.g. 750 KB/s or 3 MB/s). Use KB/s unless MB is typed.", "");
        var bps = parseCustom(txt);
        if (bps === null) { sel.value = sel.dataset.cur; return; }
        v = String(bps);
      }
      act(job.id, "/api/downloads/limit", { id: job.id, speed_limit_bps: Number(v) }, sel);
    });
    sel.addEventListener("focus", function () { sel.dataset.editing = "1"; });
    sel.addEventListener("blur", function () { delete sel.dataset.editing; });
    return sel;
  }

  function act(id, path, body, anchor) {
    if (busy[id]) return;
    busy[id] = true;
    api(path, body).then(function () {
      return refresh();
    }).catch(function (e) {
      var row = anchor && anchor.closest ? anchor.closest(".nx-dlc-row") : null;
      if (row) {
        var m = row.querySelector(".nx-dlc-msg") || document.createElement("span");
        m.className = "nx-dlc-msg";
        m.textContent = e.message;
        row.appendChild(m);
      }
    }).then(function () { delete busy[id]; });
  }

  function button(label, cls, fn) {
    var b = document.createElement("button");
    b.type = "button";
    b.className = "nx-dlc-btn " + cls;
    b.textContent = label;
    b.addEventListener("click", function (ev) { ev.preventDefault(); ev.stopPropagation(); fn(b); });
    return b;
  }

  function signature(job) {
    return [job.id, job.status, job.speed_limit_bps, job.can_pause, job.can_resume, job.can_retry].join("|");
  }

  function renderCard(card, job) {
    // The native React Downloads view already renders Pause / Resume / Retry and the speed
    // limit selector. Never rebuild or duplicate that row: rewriting it raced with React and
    // could leave the selector blank.
    if (card.querySelector('select[aria-label^="Speed limit for "]')) return;
    var row = card.querySelector(":scope > .nx-dlc-row");
    var controllable = job.can_pause || job.can_resume || job.can_retry ||
      job.status === "downloading" || job.status === "queued" || job.status === "paused";
    if (!controllable) { if (row) row.remove(); return; }
    var sig = signature(job);
    if (row && row.dataset.sig === sig) return;
    if (row && row.querySelector("select") && row.querySelector("select").dataset.editing) return;
    if (!row) {
      row = document.createElement("div");
      row.className = "nx-dlc-row";
      card.appendChild(row);
    }
    row.dataset.sig = sig;
    row.innerHTML = "";
    if (job.status === "paused") {
      var badge = document.createElement("span");
      badge.className = "nx-dlc-badge";
      badge.textContent = "Paused";
      row.appendChild(badge);
    }
    if (job.can_pause || ((job.status === "downloading" || job.status === "queued") && job.source !== "npu")) row.appendChild(button("Pause", "pause", function (b) { act(job.id, "/api/downloads/pause", { id: job.id }, b); }));
    if (job.can_resume || job.status === "paused") row.appendChild(button("Resume", "resume", function (b) { act(job.id, "/api/downloads/resume", { id: job.id }, b); }));
    if (job.can_retry) row.appendChild(button("Retry", "retry", function (b) { act(job.id, "/api/downloads/retry", { id: job.id }, b); }));
    var lbl = document.createElement("span");
    lbl.className = "nx-dlc-lbl";
    lbl.textContent = "Speed limit";
    row.appendChild(lbl);
    row.appendChild(limitSelect(job));
  }

  function renderHeader(v) {
    var bar = v.querySelector(":scope > .flex.items-center.gap-1\\.5.flex-wrap");
    if (!bar) return;
    var hdr = bar.querySelector(":scope > .nx-dlc-hdr");
    if (!hdr) {
      hdr = document.createElement("label");
      hdr.className = "nx-dlc-hdr";
      var l = document.createElement("span");
      l.className = "nx-dlc-lbl";
      l.textContent = "Max concurrent downloads";
      var sel = document.createElement("select");
      sel.className = "nx-dlc-sel";
      [["1", "1"], ["2", "2"], ["3", "3"], ["4", "4"], ["0", "Unlimited"]].forEach(function (o) {
        var op = document.createElement("option");
        op.value = o[0];
        op.textContent = o[1];
        sel.appendChild(op);
      });
      sel.addEventListener("focus", function () { sel.dataset.editing = "1"; });
      sel.addEventListener("blur", function () { delete sel.dataset.editing; });
      sel.addEventListener("change", function () {
        api("/api/downloads/config", { max_concurrent: Number(sel.value) }).then(function (c) {
          state.max = c.max_concurrent;
          render();
        }).catch(function (e) { window.alert(e.message); });
      });
      hdr.appendChild(l);
      hdr.appendChild(sel);
      bar.appendChild(hdr);
    }
    var s = hdr.querySelector("select");
    if (!s.dataset.editing && s.value !== String(state.max)) s.value = String(state.max);
  }

  function render() {
    var v = view();
    if (!v) return;
    css();
    renderHeader(v);
    cards(v).forEach(function (c) {
      var job = findJob(c.name);
      if (job) renderCard(c.el, job);
    });
  }

  var pending = false;
  var mo = new MutationObserver(function () {
    if (pending) return;
    pending = true;
    setTimeout(function () { pending = false; render(); }, 120);
  });
  function boot() {
    mo.observe(document.body, { childList: true, subtree: true });
    refresh();
    setInterval(refresh, 1500);
  }
  if (document.body) boot(); else document.addEventListener("DOMContentLoaded", boot);
})();
