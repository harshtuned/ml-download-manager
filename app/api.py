"""Data and actions behind the dashboard. Plain functions returning
JSON-serialisable dicts, so launch_ui.py stays a thin HTTP layer and this can
be tested without a server.

Heavy modules (mover -> router -> faiss / sentence-transformers) are imported
only when an action needs them, so the dashboard starts instantly.
"""
import ctypes
import json
import os
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config, database
from app.config import CFG, DATA, norm

database.init()

INDEX = DATA / "index.faiss"
MANIFEST = DATA / "folder_manifest.json"

UNDOABLE = {"moved", "corrected"}
REVIEWABLE = {"skipped_low_confidence", "dry_run", "error_missing_folder"}

# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def daemon_running():
    """run.py holds a named mutex for its whole lifetime; if it exists, the
    daemon is up. Exact, unlike guessing from the log file's age."""
    if os.name != "nt":
        return None
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenMutexW.restype = ctypes.c_void_p
    SYNCHRONIZE = 0x00100000
    h = kernel32.OpenMutexW(SYNCHRONIZE, False, "Local\\ml-download-organizer")
    if h:
        kernel32.CloseHandle(ctypes.c_void_p(h))
        return True
    return False

def _current_path(row):
    """Where the file is now: dest_path once moved/corrected, else src_path."""
    if row["dest_path"] and row["status"] != "undone":
        return row["dest_path"]
    return row["src_path"]

def _final_folder(row):
    if row["status"] == "corrected" and row["corrected_folder"]:
        return row["corrected_folder"]
    if row["status"] == "moved" and row["dest_path"]:
        return str(Path(row["dest_path"]).parent)
    return None

def _row(row):
    d = dict(row)
    current = _current_path(row)
    exists = bool(current) and Path(current).is_file()
    d["current_path"] = current
    d["file_exists"] = exists
    d["can_undo"] = row["status"] in UNDOABLE and exists
    d["can_accept"] = (row["status"] in REVIEWABLE and exists
                       and bool(row["predicted_folder"])
                       and Path(row["predicted_folder"]).is_dir())
    d["can_correct"] = exists
    return d

_manifest_cache = {"mtime": None, "rows": []}

def _manifest():
    try:
        mtime = MANIFEST.stat().st_mtime
    except FileNotFoundError:
        return []
    if mtime != _manifest_cache["mtime"]:
        try:
            rows = json.loads(MANIFEST.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _manifest_cache["rows"]   # mid-write; keep the last good copy
        _manifest_cache.update(mtime=mtime, rows=rows)
    return _manifest_cache["rows"]

def _iso(ts):
    return datetime.fromtimestamp(ts).isoformat(timespec="seconds") if ts else None

# --------------------------------------------------------------------------
# read endpoints
# --------------------------------------------------------------------------

def status():
    config.reload_if_changed()
    counts = database.counts()
    try:
        index_mtime = INDEX.stat().st_mtime
    except FileNotFoundError:
        index_mtime = None
    with _reindex_lock:
        reindex = dict(_reindex)
    return {
        "status": "online",
        "daemon_running": daemon_running(),
        "downloads_dir": CFG.get("downloads_dir", ""),
        "roots": CFG.get("roots", []),
        "threshold": CFG.get("confidence_threshold", 0.50),
        "dry_run": CFG.get("dry_run", True),
        "notifications": CFG.get("notifications", True),
        "model_name": CFG.get("model_name", "all-MiniLM-L6-v2"),
        "indexed_folders": len(_manifest()),
        "index_updated": _iso(index_mtime),
        "reindex": reindex,
        "total_logged_moves": sum(counts.values()),
        "counts": dict(counts),
    }

def _int(value, name):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise BadRequest(f"{name} must be a whole number")

def history(limit=100, status_filter=None, q=None):
    limit = max(1, min(_int(limit, "limit"), 1000))
    rows = database.recent(5000 if (status_filter or q) else limit)
    out = []
    q = (q or "").lower().strip()
    for r in rows:
        if status_filter == "review":
            if r["status"] not in REVIEWABLE:
                continue
        elif status_filter and r["status"] != status_filter:
            continue
        if q and q not in (r["filename"] or "").lower() \
                and q not in (r["predicted_folder"] or "").lower():
            continue
        out.append(_row(r))
        if len(out) >= limit:
            break
    return {"rows": out}

def review_queue():
    """Files the model wasn't sure about that are still sitting in Downloads.
    One card per file even if it was logged more than once."""
    seen, out = set(), []
    for r in database.recent(2000):
        if r["status"] not in REVIEWABLE:
            continue
        key = norm(r["src_path"])
        if key in seen or not Path(r["src_path"]).is_file():
            continue
        seen.add(key)
        out.append(_row(r))
    return {"rows": out}

def stats():
    rows = database.recent(1_000_000)
    counts = Counter(r["status"] for r in rows)

    # How often the model's choice was kept. A corrected row whose new folder
    # equals the prediction means the user accepted a low-confidence guess.
    kept = counts.get("moved", 0)
    accepted = wrong = 0
    for r in rows:
        if r["status"] == "corrected":
            if r["predicted_folder"] and r["corrected_folder"] \
                    and norm(r["predicted_folder"]) == norm(r["corrected_folder"]):
                accepted += 1
            else:
                wrong += 1
    undone = counts.get("undone", 0)
    judged = kept + accepted + wrong + undone
    acceptance = (kept + accepted) / judged if judged else None

    dest = Counter()
    for r in rows:
        f = _final_folder(r)
        if f:
            dest[f] += 1

    today = datetime.now().date()
    days = [(today - timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
    per_day = Counter((r["ts"] or "")[:10] for r in rows)

    return {
        "counts": dict(counts),
        "acceptance": acceptance,
        "judged": judged,
        "kept": kept, "accepted_guess": accepted, "corrected": wrong, "undone": undone,
        "scores": [{"score": r["score"], "status": r["status"]}
                   for r in rows[:3000] if r["score"] is not None],
        "top_destinations": [{"folder": f, "count": c} for f, c in dest.most_common(8)],
        "daily": [{"day": d, "count": per_day.get(d, 0)} for d in days],
    }

def folders(q="", limit=50):
    limit = max(1, min(_int(limit, "limit"), 500))
    terms = (q or "").lower().split()
    rows = _manifest()
    hits = []
    for m in rows:
        p = m["path"].lower()
        if all(t in p for t in terms):
            hits.append({"path": m["path"], "n_files": m.get("n_files", 0)})
    # Shallow, well-populated folders first: more likely what the user means.
    hits.sort(key=lambda h: (h["path"].count(os.sep), -h["n_files"], h["path"].lower()))
    return {"total": len(rows), "matches": len(hits), "rows": hits[:limit]}

def settings():
    config.reload_if_changed()
    return {k: CFG.get(k) for k in (
        "downloads_dir", "roots", "confidence_threshold", "dry_run",
        "notifications", "aliases", "reindex_hours", "model_name")}

# --------------------------------------------------------------------------
# actions
# --------------------------------------------------------------------------

class BadRequest(ValueError):
    pass

def _row_id(body):
    try:
        return int(body["id"])
    except (KeyError, TypeError, ValueError):
        raise BadRequest("missing or invalid 'id'")

def undo(body):
    from app import mover
    return mover.undo(_row_id(body))

def undo_last():
    from app import mover
    return mover.undo_last() or {"status": "error", "error": "nothing to undo"}

def correct(body):
    folder = (body.get("folder") or "").strip()
    if not folder:
        raise BadRequest("missing 'folder'")
    from app import mover
    return mover.correct(_row_id(body), folder)

def accept(body):
    row = database.get(_row_id(body))
    if not row or not row["predicted_folder"]:
        return {"status": "error", "error": "no prediction to accept"}
    from app import mover
    return mover.correct(row["id"], row["predicted_folder"])

def reveal(body):
    row = database.get(_row_id(body))
    if not row:
        return {"status": "error", "error": "no such row"}
    from app.actions import reveal as _reveal
    _reveal(_current_path(row))
    return {"status": "ok"}

_reindex_lock = threading.Lock()
_reindex = {"running": False, "started": None, "finished": None, "error": None,
            "folders": None}

def _do_reindex():
    try:
        from app import indexer
        if not indexer.build():
            raise RuntimeError("no folders found under the configured roots")
        with _reindex_lock:
            _reindex.update(error=None, folders=len(_manifest()))
    except Exception as e:
        with _reindex_lock:
            _reindex["error"] = str(e)
    finally:
        with _reindex_lock:
            _reindex.update(running=False, finished=_iso(time.time()))

def reindex():
    with _reindex_lock:
        if _reindex["running"]:
            return {"status": "already_running", **_reindex}
        _reindex.update(running=True, started=_iso(time.time()), error=None)
    threading.Thread(target=_do_reindex, daemon=True).start()
    return {"status": "started"}

def save_settings(body):
    updates = {}
    if "confidence_threshold" in body:
        try:
            t = float(body["confidence_threshold"])
        except (TypeError, ValueError):
            raise BadRequest("confidence_threshold must be a number")
        if not 0.0 <= t <= 1.0:
            raise BadRequest("confidence_threshold must be between 0 and 1")
        updates["confidence_threshold"] = round(t, 3)
    for key in ("dry_run", "notifications"):
        if key in body:
            if not isinstance(body[key], bool):
                raise BadRequest(f"{key} must be true or false")
            updates[key] = body[key]
    if "reindex_hours" in body:
        try:
            h = float(body["reindex_hours"])
        except (TypeError, ValueError):
            raise BadRequest("reindex_hours must be a number")
        if h < 1:
            raise BadRequest("reindex_hours must be at least 1")
        updates["reindex_hours"] = h
    if "roots" in body:
        roots = body["roots"]
        if not isinstance(roots, list) or not all(isinstance(r, str) for r in roots):
            raise BadRequest("roots must be a list of paths")
        roots = [r.strip() for r in roots if r.strip()]
        if not roots:
            raise BadRequest("at least one root folder is required")
        missing = [r for r in roots if not Path(r).expanduser().is_dir()]
        if missing:
            raise BadRequest("folder not found: " + ", ".join(missing))
        updates["roots"] = roots
    if "aliases" in body:
        aliases = body["aliases"]
        if not isinstance(aliases, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in aliases.items()):
            raise BadRequest("aliases must map words to phrases")
        updates["aliases"] = {k.strip().lower(): v.strip()
                              for k, v in aliases.items() if k.strip() and v.strip()}
    if not updates:
        raise BadRequest("nothing to save")
    config.save(updates)
    return {"status": "saved", "settings": settings()}
