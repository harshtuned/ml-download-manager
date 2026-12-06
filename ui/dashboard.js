/**
 * ML Download Organizer - Dashboard
 * Talks to the JSON API in launch_ui.py / app/api.py. All data from the API
 * (file names, paths) is inserted with textContent, never innerHTML.
 */
(() => {
  "use strict";

  const POLL_MS = 5000;
  const $ = (id) => document.getElementById(id);

  const state = {
    status: null,
    stats: null,
    settings: null,
    settingsDirty: false,
    maxSeenId: null,
    activeTab: "activity",
    wasReindexing: false,
    pollTimer: null,
    offline: false,
  };

  // ------------------------------------------------------------------------
  // Helpers
  // ------------------------------------------------------------------------

  async function api(path, body) {
    const opts = body === undefined ? {} : {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    };
    let res;
    try {
      res = await fetch(path, opts);
    } catch (e) {
      throw new Error("Dashboard server is not reachable. Is launch_ui.py running?");
    }
    let data = {};
    try { data = await res.json(); } catch (_) { /* empty body */ }
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
    return data;
  }

  /** h("div", {class: "x", onclick: fn}, "text", childNode, ...) */
  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
      else if (k === "class") el.className = v;
      else if (k === "style") el.style.cssText = v;
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const c of children.flat()) {
      if (c === null || c === undefined || c === false) continue;
      el.append(c instanceof Node ? c : document.createTextNode(String(c)));
    }
    return el;
  }

  function svgIcon(path, size = 14) {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("width", size);
    svg.setAttribute("height", size);
    svg.setAttribute("fill", "none");
    svg.setAttribute("stroke", "currentColor");
    svg.setAttribute("stroke-width", "2.2");
    svg.setAttribute("stroke-linecap", "round");
    svg.setAttribute("stroke-linejoin", "round");
    svg.innerHTML = path; // static, trusted markup only
    return svg;
  }
  const ICONS = {
    undo: '<path d="M3 7v6h6"/><path d="M21 17a9 9 0 0 0-15-6.7L3 13"/>',
    fix: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    open: '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/>',
    check: '<polyline points="20 6 9 17 4 12"/>',
    folder: '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
    spinner: '<path d="M21 12a9 9 0 1 1-6.2-8.6"/>',
  };

  const basename = (p) => (p || "").replace(/[\\/]+$/, "").split(/[\\/]/).pop() || p || "";
  const dirname = (p) => (p || "").replace(/[\\/][^\\/]*$/, "");
  const extOf = (name) => {
    const m = /\.([a-z0-9]{1,5})$/i.exec(name || "");
    return m ? m[1].toLowerCase() : "file";
  };
  const fmtScore = (s) => (s === null || s === undefined ? "–" : Number(s).toFixed(2));
  const pct = (x) => `${Math.round(x * 100)}%`;

  function timeAgo(iso) {
    if (!iso) return "";
    const then = new Date(iso);
    const sec = Math.round((Date.now() - then.getTime()) / 1000);
    if (sec < 45) return "just now";
    if (sec < 3600) return `${Math.round(sec / 60)} min ago`;
    if (sec < 86400) return `${Math.round(sec / 3600)} h ago`;
    if (sec < 7 * 86400) return `${Math.round(sec / 86400)} d ago`;
    return then.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  }

  function debounce(fn, ms) {
    let t;
    return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
  }

  const STATUS = {
    moved: ["Moved", "chip-moved"],
    skipped_low_confidence: ["Needs review", "chip-review"],
    corrected: ["Corrected", "chip-corrected"],
    undone: ["Undone", "chip-undone"],
    dry_run: ["Dry run", "chip-dry"],
    error_missing_folder: ["Folder missing", "chip-error"],
    undo_failed_missing: ["Undo failed", "chip-error"],
  };
  function chip(status) {
    const [label, cls] = STATUS[status] ||
      (status && status.startsWith("error") ? ["Error", "chip-error"] : [status, "chip-undone"]);
    return h("span", { class: `chip ${cls}`, title: status }, label);
  }

  function threshold() {
    return state.status ? Number(state.status.threshold) : 0.5;
  }

  function confBar(score) {
    const t = threshold();
    const s = Math.max(0, Math.min(1, Number(score) || 0));
    const cls = s >= t ? "high" : s >= t - 0.1 ? "mid" : "low";
    return h("div", { class: "conf", title: `Similarity ${fmtScore(score)} (threshold ${t.toFixed(2)})` },
      h("div", { class: "conf-track" },
        h("div", { class: "conf-zone", style: `left:${(t * 100).toFixed(1)}%` }),
        h("div", { class: `conf-fill ${cls}`, style: `width:${(s * 100).toFixed(1)}%` }),
        h("div", { class: "conf-mark", style: `left:calc(${(t * 100).toFixed(1)}% - 1px)` })),
      h("span", { class: "conf-num" }, fmtScore(score)));
  }

  // ------------------------------------------------------------------------
  // Toasts
  // ------------------------------------------------------------------------

  function toast(msg, { type = "ok", detail, action, ms = 4500 } = {}) {
    const icon = { ok: "✓", err: "!", info: "i" }[type] || "i";
    const node = h("div", { class: `toast ${type}`, role: "status" },
      h("span", { class: "t-icon" }, icon),
      h("div", { style: "flex:1" }, msg, detail ? h("small", {}, detail) : null),
      action ? h("button", {
        class: "act",
        onclick: () => { action.fn(); dismiss(); },
      }, action.label) : null);
    const dismiss = () => {
      node.classList.add("out");
      setTimeout(() => node.remove(), 260);
    };
    $("toast-stack").append(node);
    setTimeout(dismiss, action ? ms + 3000 : ms);
  }

  function showResult(res, successText) {
    if (!res || res.status === "error" || res.status === "undo_failed_missing") {
      toast("That didn't work", {
        type: "err",
        detail: (res && (res.error || "The file is no longer where it was moved to.")) || "Unknown error",
      });
      return false;
    }
    toast(successText(res), { detail: res.to || res.restored_to || res.folder });
    return true;
  }

  // ------------------------------------------------------------------------
  // Status, banners, stat cards
  // ------------------------------------------------------------------------

  function renderStatus() {
    const s = state.status;
    const pill = $("daemon-pill");
    pill.classList.remove("on", "off");
    if (state.offline) {
      pill.classList.add("off");
      $("daemon-text").textContent = "Dashboard offline";
    } else if (s.daemon_running === true) {
      pill.classList.add("on");
      $("daemon-text").textContent = "Watcher running";
    } else if (s.daemon_running === false) {
      pill.classList.add("off");
      $("daemon-text").textContent = "Watcher stopped";
    } else {
      $("daemon-text").textContent = "Watcher: unknown";
    }
    if (state.offline || !s) { renderBanners(); return; }

    $("dash-subtitle").replaceChildren(
      "Watching ", h("span", { class: "mono" }, s.downloads_dir),
      ` and filing into ${s.indexed_folders} indexed folders when confidence reaches ${Number(s.threshold).toFixed(2)}.`);

    const c = s.counts || {};
    const total = s.total_logged_moves || 0;
    $("val-processed").textContent = total;
    $("foot-processed").textContent = `${c.skipped_low_confidence || 0} low-confidence`;
    $("val-moved").textContent = c.moved || 0;
    $("foot-moved").textContent = `${c.corrected || 0} corrected, ${c.undone || 0} undone`;

    // Re-index button state
    const busy = s.reindex && s.reindex.running;
    const btn = $("btn-reindex");
    btn.disabled = busy;
    btn.querySelector("svg").classList.toggle("spin", busy);
    $("btn-reindex-text").textContent = busy ? "Indexing…" : "Re-index folders";
    if (state.wasReindexing && !busy) {
      if (s.reindex.error) toast("Re-index failed", { type: "err", detail: s.reindex.error });
      else toast(`Re-index complete: ${s.indexed_folders} folders`);
      if (state.activeTab === "index") loadFolders();
    }
    state.wasReindexing = busy;

    renderIndexSummary();
    renderBanners();
  }

  function renderBanners() {
    const stack = $("banner-stack");
    stack.replaceChildren();
    const s = state.status;
    if (state.offline) {
      stack.append(h("div", { class: "banner banner-error" },
        h("strong", {}, "Can't reach the dashboard server."),
        " Start it with ", h("code", {}, "python launch_ui.py"), ". Retrying…"));
      return;
    }
    if (!s) return;
    if (s.daemon_running === false) {
      stack.append(h("div", { class: "banner banner-error" },
        h("strong", {}, "The watcher isn't running,"),
        " so new downloads won't be sorted. Start it with ",
        h("code", {}, "pythonw app/run.py"), " or sign out and back in if autostart is installed."));
    }
    if (s.dry_run) {
      stack.append(h("div", { class: "banner banner-warn" },
        h("strong", {}, "Dry run is on:"), " predictions are logged but files are not moved.",
        h("button", {
          class: "btn btn-secondary btn-sm banner-action",
          onclick: async () => {
            try {
              await api("/api/settings", { dry_run: false });
              toast("Dry run turned off. Files will now be moved.");
              state.settings = null;
              refresh();
            } catch (e) { toast("Couldn't save", { type: "err", detail: e.message }); }
          },
        }, "Turn off")));
    }
    if (s.reindex && s.reindex.running) {
      stack.append(h("div", { class: "banner banner-info" },
        h("strong", {}, "Re-indexing folders…"),
        " Routing keeps using the previous index until this finishes."));
    }
  }

  function renderAcceptance() {
    const st = state.stats;
    if (!st) return;
    $("val-accuracy").textContent = st.acceptance === null ? "–" : pct(st.acceptance);
    $("foot-accuracy").textContent = st.judged
      ? `${st.kept + st.accepted_guess} of ${st.judged} kept`
      : "no decisions yet";
  }

  // ------------------------------------------------------------------------
  // Activity table
  // ------------------------------------------------------------------------

  function destCell(r) {
    let folder, sub = null;
    if (r.status === "corrected") {
      folder = r.corrected_folder;
      if (r.predicted_folder && r.predicted_folder !== r.corrected_folder) {
        sub = h("div", { class: "dest-was", title: r.predicted_folder }, `guessed ${basename(r.predicted_folder)}`);
      }
    } else if (r.status === "moved" && r.dest_path) {
      folder = dirname(r.dest_path);
    } else {
      folder = r.predicted_folder;
      if (folder && r.status !== "undone") sub = h("div", { class: "file-gone" }, "best guess");
    }
    if (!folder) return h("td", { class: "dest" }, h("span", { class: "muted" }, "—"));
    return h("td", { class: "dest", title: folder },
      h("div", { class: "dest-name" }, basename(folder)),
      h("div", { class: "dest-path" }, folder),
      sub);
  }

  function actionButtons(r) {
    const wrap = h("div", { class: "row-actions" });
    if (r.can_accept) {
      wrap.append(h("button", {
        class: "act primary", title: `Move to ${r.predicted_folder}`,
        onclick: (e) => doAccept(r, e.currentTarget),
      }, svgIcon(ICONS.check), "Accept"));
    }
    if (r.can_undo) {
      wrap.append(h("button", {
        class: "act danger", title: "Put the file back in Downloads",
        onclick: (e) => doUndo(r, e.currentTarget),
      }, svgIcon(ICONS.undo), "Undo"));
    }
    if (r.can_correct) {
      wrap.append(h("button", {
        class: "act", title: "Move to a different folder and teach the model",
        onclick: () => openCorrect(r),
      }, svgIcon(ICONS.fix), "Fix"));
    }
    if (r.file_exists) {
      wrap.append(h("button", {
        class: "act", title: "Show in File Explorer",
        onclick: () => api("/api/reveal", { id: r.id }).catch((e) => toast("Couldn't open", { type: "err", detail: e.message })),
      }, svgIcon(ICONS.open)));
    }
    return wrap;
  }

  function renderLatest(r) {
    const box = $("latest");
    if (!r) { box.hidden = true; return; }
    box.hidden = false;
    const ext = extOf(r.filename);
    let folder;
    if (r.status === "corrected") folder = r.corrected_folder;
    else if (r.status === "moved" && r.dest_path) folder = dirname(r.dest_path);
    else folder = r.predicted_folder;
    const waiting = r.status === "skipped_low_confidence";
    box.classList.toggle("is-review", waiting);
    $("latest-state").textContent =
      waiting ? "Waiting for review. Best guess:" : r.status === "undone" ? "Moved back to Downloads" : "Last filed";
    $("latest-when").textContent = timeAgo(r.ts);
    $("latest-ext").className = `file-ext ${ext}`;
    $("latest-ext").textContent = ext.slice(0, 4);
    $("latest-name").textContent = r.filename;
    $("latest-name").title = r.filename;
    $("latest-folder").textContent = folder ? basename(folder) : "Downloads";
    $("latest-path").textContent = folder || "";
    $("latest-path").title = folder || "";
    $("latest-gauge").replaceChildren(confBar(r.score));
  }

  function renderActivity(rows, isFirstLoad, filtered = false) {
    if (!filtered) renderLatest(rows[0]);
    const body = $("activity-body");
    const prevMax = state.maxSeenId;
    body.replaceChildren(...rows.map((r) => {
      const ext = extOf(r.filename);
      const tr = h("tr", { "data-id": r.id },
        h("td", { class: "when", title: r.ts }, timeAgo(r.ts)),
        h("td", {},
          h("div", { class: "file-cell", title: r.current_path || r.filename },
            h("span", { class: `file-ext ${ext}` }, ext.slice(0, 4)),
            h("div", { style: "min-width:0" },
              h("div", { class: "file-name" }, r.filename),
              r.file_exists ? null : h("div", { class: "file-gone" }, "file no longer at this location")))),
        destCell(r),
        h("td", {}, confBar(r.score)),
        h("td", {}, chip(r.status)),
        h("td", {}, actionButtons(r)));
      if (!isFirstLoad && prevMax !== null && r.id > prevMax) tr.classList.add("flash");
      return tr;
    }));
    $("activity-empty").hidden = rows.length > 0;

    const newest = rows.reduce((m, r) => Math.max(m, r.id), 0);
    if (!isFirstLoad && prevMax !== null && newest > prevMax) {
      rows.filter((r) => r.id > prevMax).slice(0, 3).forEach((r) => {
        const where = r.status === "moved" ? basename(dirname(r.dest_path)) : "Downloads (needs review)";
        toast(`New: ${r.filename}`, { type: "info", detail: `→ ${where} · ${fmtScore(r.score)}` });
      });
    }
    if (newest > (state.maxSeenId || 0)) state.maxSeenId = newest;
  }

  async function loadActivity(isFirstLoad = false) {
    const q = $("activity-search").value.trim();
    const status = $("activity-filter").value;
    const params = new URLSearchParams({ limit: 100 });
    if (q) params.set("q", q);
    if (status) params.set("status", status);
    const data = await api(`/api/history?${params}`);
    // Only announce new arrivals on the unfiltered view.
    renderActivity(data.rows, isFirstLoad || Boolean(q || status), Boolean(q || status));
  }

  // ------------------------------------------------------------------------
  // Review queue
  // ------------------------------------------------------------------------

  function renderReview(rows) {
    $("val-review").textContent = rows.length;
    const badge = $("badge-review");
    badge.hidden = rows.length === 0;
    badge.textContent = rows.length;

    const grid = $("review-grid");
    grid.replaceChildren(...rows.map((r) => {
      const ext = extOf(r.filename);
      return h("article", { class: "review-card", "data-id": r.id },
        h("div", { class: "file-cell", style: "max-width:none", title: r.src_path },
          h("span", { class: `file-ext ${ext}` }, ext.slice(0, 4)),
          h("div", { style: "min-width:0" },
            h("div", { class: "file-name" }, r.filename),
            h("div", { class: "when" }, timeAgo(r.ts)))),
        h("div", { class: "review-guess" },
          h("div", { class: "label" }, "Best guess"),
          r.predicted_folder
            ? h("div", { title: r.predicted_folder },
              h("div", { class: "dest-name" }, basename(r.predicted_folder)),
              h("div", { class: "dest-path" }, r.predicted_folder))
            : h("div", { class: "muted" }, "No prediction"),
          h("div", { style: "margin-top:.5rem" }, confBar(r.score))),
        h("div", { class: "review-actions" },
          r.can_accept ? h("button", {
            class: "btn btn-primary btn-sm",
            onclick: (e) => doAccept(r, e.currentTarget),
          }, svgIcon(ICONS.check), "Accept guess") : null,
          h("button", { class: "btn btn-secondary btn-sm", onclick: () => openCorrect(r) },
            svgIcon(ICONS.folder), "Choose folder")));
    }));
    $("review-empty").hidden = rows.length > 0;
  }

  async function loadReview() {
    const data = await api("/api/review");
    renderReview(data.rows);
  }

  // ------------------------------------------------------------------------
  // Actions
  // ------------------------------------------------------------------------

  function busy(btn, on, label) {
    if (!btn) return;
    if (on) {
      btn.dataset.html = btn.innerHTML;
      btn.disabled = true;
      btn.replaceChildren(h("span", { style: "display:inline-flex" }, (() => { const s = svgIcon(ICONS.spinner); s.classList.add("spin"); return s; })()), label || "");
    } else if (btn.isConnected && btn.dataset.html !== undefined) {
      btn.innerHTML = btn.dataset.html; // restoring our own static markup
      btn.disabled = false;
    }
  }

  async function doUndo(r, btn) {
    busy(btn, true, "Undoing");
    try {
      const res = await api("/api/undo", { id: r.id });
      showResult(res, (x) => `Restored ${x.file || r.filename} to Downloads`);
    } catch (e) {
      toast("Undo failed", { type: "err", detail: e.message });
    } finally {
      busy(btn, false);
      refresh();
    }
  }

  async function doAccept(r, btn) {
    busy(btn, true, "Learning…");
    try {
      const res = await api("/api/accept", { id: r.id });
      showResult(res, (x) => `Moved ${x.file} → ${basename(x.folder)}`);
    } catch (e) {
      toast("Couldn't move file", { type: "err", detail: e.message });
    } finally {
      busy(btn, false);
      refresh();
    }
  }

  async function undoLast() {
    const btn = $("btn-undo-last");
    busy(btn, true, "Undoing…");
    try {
      const res = await api("/api/undo-last", {});
      showResult(res, (x) => `Restored ${x.file} to Downloads`);
    } catch (e) {
      toast("Undo failed", { type: "err", detail: e.message });
    } finally {
      busy(btn, false);
      refresh();
    }
  }

  async function reindex() {
    try {
      const res = await api("/api/reindex", {});
      if (res.status === "already_running") toast("A re-index is already running", { type: "info" });
      else toast("Re-index started", { type: "info", detail: "This can take a minute for large drives." });
      state.wasReindexing = true;
      refreshStatus();
    } catch (e) {
      toast("Couldn't start re-index", { type: "err", detail: e.message });
    }
  }

  // ------------------------------------------------------------------------
  // Correct-folder dialog
  // ------------------------------------------------------------------------

  const modal = { row: null, selected: null };

  function looksLikePath(s) {
    return /^[a-z]:[\\/]/i.test(s) || s.startsWith("\\\\") || s.startsWith("/") || s.startsWith("~");
  }

  function selectFolder(path, li) {
    modal.selected = path;
    $("correct-results").querySelectorAll("li").forEach((x) => x.classList.remove("selected"));
    if (li) li.classList.add("selected");
    $("correct-selected").textContent = path;
    $("correct-selected").title = path;
    $("correct-submit").disabled = false;
  }

  function folderItem(path, nFiles, opts = {}) {
    const li = h("li", { title: path, ...(opts.attrs || {}) },
      h("span", { class: "f-icon" }, svgIcon(ICONS.folder, 16)),
      h("span", { class: "f-path" }, h("b", {}, opts.label || basename(path)), path),
      nFiles !== null && nFiles !== undefined ? h("span", { class: "f-count" }, `${nFiles} files`) : null);
    return li;
  }

  const searchCorrect = debounce(async () => {
    const q = $("correct-search").value.trim();
    const list = $("correct-results");
    let data;
    try {
      data = await api(`/api/folders?${new URLSearchParams({ q: looksLikePath(q) ? "" : q, limit: 60 })}`);
    } catch (e) {
      list.replaceChildren(h("li", { class: "f-empty" }, e.message));
      return;
    }
    const items = [];
    if (looksLikePath(q)) {
      const li = folderItem(q, null, { label: "Use this path" });
      li.addEventListener("click", () => selectFolder(q, li));
      items.push(li);
    }
    for (const f of looksLikePath(q) ? [] : data.rows) {
      const li = folderItem(f.path, f.n_files);
      li.addEventListener("click", () => selectFolder(f.path, li));
      li.addEventListener("dblclick", () => { selectFolder(f.path, li); submitCorrect(); });
      if (f.path === modal.selected) li.classList.add("selected");
      items.push(li);
    }
    if (!items.length) items.push(h("li", { class: "f-empty" }, "No indexed folder matches. Paste a full path instead."));
    list.replaceChildren(...items);
  }, 180);

  function openCorrect(r) {
    modal.row = r;
    modal.selected = null;
    $("correct-file").textContent = r.filename;
    $("correct-selected").textContent = "No folder selected";
    $("correct-submit").disabled = true;
    $("correct-submit").textContent = "Move here";
    // Start from the predicted folder's parent: the right answer is usually a sibling.
    const seed = r.predicted_folder ? basename(dirname(r.predicted_folder)) : "";
    $("correct-search").value = seed;
    $("correct-modal").showModal();
    $("correct-search").focus();
    $("correct-search").select();
    searchCorrect();
  }

  async function submitCorrect(ev) {
    if (ev) ev.preventDefault();
    if (!modal.row || !modal.selected) return;
    const btn = $("correct-submit");
    btn.disabled = true;
    btn.textContent = "Moving & learning…";
    try {
      const res = await api("/api/correct", { id: modal.row.id, folder: modal.selected });
      if (showResult(res, (x) => `Moved ${x.file} → ${basename(x.folder)}${x.centroid_updated ? " · model updated" : ""}`)) {
        $("correct-modal").close();
      }
    } catch (e) {
      toast("Couldn't move file", { type: "err", detail: e.message });
    } finally {
      btn.disabled = false;
      btn.textContent = "Move here";
      refresh();
    }
  }

  // ------------------------------------------------------------------------
  // Insights
  // ------------------------------------------------------------------------

  function renderHistogram() {
    const st = state.stats;
    const box = $("histogram");
    if (!st) return;
    const BINS = 20;
    const t = threshold();
    const counts = new Array(BINS).fill(0);
    st.scores.forEach(({ score }) => {
      const i = Math.min(BINS - 1, Math.max(0, Math.floor(score * BINS)));
      counts[i] += 1;
    });
    const max = Math.max(1, ...counts);
    const bars = counts.map((c, i) => {
      const lo = i / BINS, hi = (i + 1) / BINS;
      const cls = c === 0 ? "zero" : lo + 1e-9 >= t ? "auto" : "low";
      return h("div", {
        class: `hbar ${cls}`,
        style: `height:${c ? Math.max(4, (c / max) * 100) : 1}%`,
        "data-tip": `${lo.toFixed(2)}–${hi.toFixed(2)}: ${c} file${c === 1 ? "" : "s"}`,
      });
    });
    const axis = [0, 0.25, 0.5, 0.75, 1].map((v) =>
      h("span", { class: "hist-axis", style: `left:${v * 100}%` }, v.toFixed(2)));
    const line = h("div", { class: "hist-threshold", style: `left:${t * 100}%` },
      h("span", {}, `threshold ${t.toFixed(2)}`));
    box.style.setProperty("--t", t);
    box.replaceChildren(...bars, ...axis, line);
  }

  function barList(container, items, emptyText) {
    const max = Math.max(1, ...items.map((i) => i.count));
    container.replaceChildren(...(items.length ? items.map((i) =>
      h("div", { class: "bar-item", title: i.title || i.label },
        h("div", { class: "bar-top" },
          h("span", { class: "name" }, i.label),
          h("span", { class: "count" }, i.count)),
        h("div", { class: "bar-track" },
          h("div", { class: "bar-fill", style: `width:${(i.count / max) * 100}%;${i.color ? `background:${i.color}` : ""}` }))))
      : [h("p", { class: "muted" }, emptyText)]));
  }

  function renderInsights() {
    const st = state.stats;
    if (!st) return;
    renderHistogram();

    const c = st.counts;
    const errors = Object.entries(c).filter(([k]) => k.startsWith("error")).reduce((a, [, v]) => a + v, 0);
    barList($("outcome-bars"), [
      { label: "Filed automatically", count: c.moved || 0, color: "var(--moved)" },
      { label: "Left for review", count: c.skipped_low_confidence || 0, color: "var(--review)" },
      { label: "Corrected or accepted", count: c.corrected || 0, color: "var(--fix)" },
      { label: "Undone", count: c.undone || 0, color: "var(--ink-3)" },
      { label: "Dry run", count: c.dry_run || 0, color: "var(--hl)" },
      { label: "Errors", count: errors, color: "var(--err)" },
    ].filter((i) => i.count > 0), "No activity yet.");

    barList($("dest-bars"), st.top_destinations.map((d) => ({
      label: basename(d.folder), title: d.folder, count: d.count,
    })), "No files moved yet.");

    const maxDay = Math.max(1, ...st.daily.map((d) => d.count));
    $("daily-chart").replaceChildren(...st.daily.map((d) => {
      const date = new Date(`${d.day}T00:00:00`);
      return h("div", { class: "dcol", title: `${date.toDateString()}: ${d.count}` },
        h("span", { class: "dnum" }, d.count || ""),
        h("div", { class: `dbar ${d.count ? "" : "zero"}`, style: `height:${d.count ? Math.max(4, (d.count / maxDay) * 100) : 2}%` }),
        h("span", { class: "dlabel" }, date.toLocaleDateString(undefined, { day: "numeric", month: "short" })));
    }));
  }

  async function loadStats() {
    state.stats = await api("/api/stats");
    renderAcceptance();
    if (state.activeTab === "insights") renderInsights();
    if (state.activeTab === "settings") renderThresholdPreview();
  }

  // ------------------------------------------------------------------------
  // Folder index
  // ------------------------------------------------------------------------

  function renderIndexSummary() {
    const s = state.status;
    if (!s) return;
    $("idx-count").textContent = s.indexed_folders;
    $("idx-updated").textContent = s.index_updated ? `${timeAgo(s.index_updated)} (${new Date(s.index_updated).toLocaleString()})` : "never";
    $("idx-model").textContent = s.model_name;
    $("idx-roots").replaceChildren(...(s.roots || []).map((r) => h("span", { class: "path-chip" }, r)));
  }

  const loadFolders = debounce(async () => {
    const q = $("index-search").value.trim();
    try {
      const data = await api(`/api/folders?${new URLSearchParams({ q, limit: 200 })}`);
      $("index-matches").textContent = q
        ? `${data.matches} of ${data.total} folders match${data.matches > data.rows.length ? ` · showing ${data.rows.length}` : ""}`
        : `${data.total} folders · showing ${data.rows.length}`;
      $("folder-list").replaceChildren(...(data.rows.length
        ? data.rows.map((f) => folderItem(f.path, f.n_files))
        : [h("li", { class: "f-empty" }, data.total ? "No folders match." : "The index is empty. Click Re-index folders.")]));
    } catch (e) {
      $("folder-list").replaceChildren(h("li", { class: "f-empty" }, e.message));
    }
  }, 180);

  // ------------------------------------------------------------------------
  // Settings
  // ------------------------------------------------------------------------

  function aliasesToText(a) {
    return Object.entries(a || {}).map(([k, v]) => `${k} = ${v}`).join("\n");
  }
  function textToAliases(text) {
    const out = {};
    text.split(/\r?\n/).forEach((line, i) => {
      if (!line.trim()) return;
      const m = /^\s*([^=]+?)\s*=\s*(.+?)\s*$/.exec(line);
      if (!m) throw new Error(`Alias line ${i + 1} should look like "short = full phrase"`);
      out[m[1].toLowerCase()] = m[2];
    });
    return out;
  }

  function fillSettings() {
    const s = state.settings;
    if (!s) return;
    $("set-threshold").value = s.confidence_threshold;
    $("threshold-value").textContent = Number(s.confidence_threshold).toFixed(2);
    $("set-dryrun").checked = Boolean(s.dry_run);
    $("set-notify").checked = s.notifications !== false;
    $("set-reindex-hours").value = s.reindex_hours ?? 24;
    $("set-roots").value = (s.roots || []).join("\n");
    $("set-aliases").value = aliasesToText(s.aliases);
    $("set-downloads").textContent = s.downloads_dir;
    state.settingsDirty = false;
    $("settings-status").textContent = "";
    renderThresholdPreview();
  }

  function renderThresholdPreview() {
    const t = Number($("set-threshold").value);
    $("threshold-value").textContent = t.toFixed(2);
    const el = $("set-threshold");
    el.style.setProperty("--p", `${((t - el.min) / (el.max - el.min)) * 100}%`);
    const st = state.stats;
    const box = $("threshold-preview");
    if (!st || !st.scores.length) {
      box.textContent = "Once files have been routed, this will show how many would be moved at the chosen threshold.";
      return;
    }
    const n = st.scores.length;
    const would = st.scores.filter((x) => x.score >= t).length;
    box.replaceChildren(
      "At ", h("strong", {}, t.toFixed(2)), ", ",
      h("strong", {}, `${would} of ${n}`), ` past files (${pct(would / n)}) would have been moved automatically; `,
      h("strong", {}, `${n - would}`), " would have waited for review.");
  }

  async function loadSettings(force = false) {
    if (state.settingsDirty && !force) return;
    state.settings = await api("/api/settings");
    fillSettings();
  }

  async function saveSettings(ev) {
    ev.preventDefault();
    let aliases;
    try {
      aliases = textToAliases($("set-aliases").value);
    } catch (e) {
      toast("Check your aliases", { type: "err", detail: e.message });
      return;
    }
    const body = {
      confidence_threshold: Number($("set-threshold").value),
      dry_run: $("set-dryrun").checked,
      notifications: $("set-notify").checked,
      reindex_hours: Number($("set-reindex-hours").value),
      roots: $("set-roots").value.split(/\r?\n/).map((x) => x.trim()).filter(Boolean),
      aliases,
    };
    const prev = state.settings || {};
    const needsReindex =
      JSON.stringify(body.roots) !== JSON.stringify(prev.roots || []) ||
      JSON.stringify(aliases) !== JSON.stringify(prev.aliases || {});
    const btn = $("btn-settings-save");
    btn.disabled = true;
    try {
      const res = await api("/api/settings", body);
      state.settings = res.settings;
      fillSettings();
      toast("Settings saved", {
        detail: "The watcher picks them up on its next file.",
        action: needsReindex ? { label: "Re-index now", fn: reindex } : null,
      });
      refresh();
    } catch (e) {
      toast("Couldn't save settings", { type: "err", detail: e.message });
    } finally {
      btn.disabled = false;
    }
  }

  // ------------------------------------------------------------------------
  // Tabs, polling, wiring
  // ------------------------------------------------------------------------

  function setTab(name, push = true) {
    if (!document.getElementById(`panel-${name}`)) name = "activity";
    state.activeTab = name;
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === name));
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === `panel-${name}`));
    if (push) history.replaceState(null, "", `#${name}`);
    if (name === "insights") (state.stats ? Promise.resolve(renderInsights()) : loadStats()).catch(() => { });
    if (name === "index") loadFolders();
    if (name === "settings") loadSettings().catch((e) => toast("Couldn't load settings", { type: "err", detail: e.message }));
  }

  async function refreshStatus() {
    try {
      state.status = await api("/api/status");
      state.offline = false;
    } catch (e) {
      state.offline = true;
    }
    renderStatus();
  }

  async function refresh(isFirstLoad = false) {
    await refreshStatus();
    if (state.offline) return;
    await Promise.allSettled([loadActivity(isFirstLoad), loadReview(), loadStats()]);
  }

  function schedule() {
    clearTimeout(state.pollTimer);
    const live = $("live-indicator");
    if (document.hidden) {
      live.classList.add("paused");
      live.lastChild.textContent = "Paused";
      return;
    }
    live.classList.remove("paused");
    live.lastChild.textContent = "Live";
    state.pollTimer = setTimeout(async () => {
      await refresh();
      schedule();
    }, POLL_MS);
  }

  function wire() {
    document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => setTab(t.dataset.tab)));
    $("btn-undo-last").addEventListener("click", undoLast);
    $("btn-reindex").addEventListener("click", reindex);

    const reloadActivity = debounce(() => loadActivity(true).catch(() => { }), 200);
    $("activity-search").addEventListener("input", reloadActivity);
    $("activity-filter").addEventListener("change", reloadActivity);

    $("index-search").addEventListener("input", loadFolders);

    $("correct-search").addEventListener("input", searchCorrect);
    $("correct-form").addEventListener("submit", submitCorrect);
    $("correct-close").addEventListener("click", () => $("correct-modal").close());
    $("correct-cancel").addEventListener("click", () => $("correct-modal").close());
    $("correct-modal").addEventListener("click", (e) => {
      if (e.target === e.currentTarget) e.currentTarget.close(); // backdrop click
    });

    const form = $("settings-form");
    form.addEventListener("submit", saveSettings);
    form.addEventListener("input", () => {
      state.settingsDirty = true;
      $("settings-status").textContent = "Unsaved changes";
    });
    $("set-threshold").addEventListener("input", renderThresholdPreview);
    $("btn-settings-reset").addEventListener("click", () => loadSettings(true));

    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) refresh().then(schedule);
      else schedule();
    });
    window.addEventListener("hashchange", () => setTab(location.hash.slice(1), false));
    // Relative times ("2 min ago") drift; keep them fresh between polls.
    setInterval(() => {
      document.querySelectorAll("#activity-body .when").forEach((td) => { td.textContent = timeAgo(td.title); });
    }, 30000);
  }

  document.addEventListener("DOMContentLoaded", async () => {
    wire();
    // Loading placeholders
    $("activity-body").replaceChildren(...Array.from({ length: 5 }, () =>
      h("tr", {}, ...Array.from({ length: 6 }, () => h("td", {}, h("div", { class: "skeleton" }))))));
    setTab(location.hash.slice(1) || "activity", false);
    await refresh(true);
    schedule();
  });
})();
