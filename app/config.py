import json
import os
import stat
from pathlib import Path

# Anchor everything to the project folder so the app works no matter which
# directory it is launched from (Task Scheduler, double-click, `cd app`, ...).
BASE = Path(__file__).resolve().parent.parent
DATA = BASE / "data"

_CONFIG = BASE / "config.json"
if not _CONFIG.exists():
    # config.json is personal (gitignored); a fresh clone only has the template.
    raise SystemExit(f"config.json not found. Copy config.example.json to {_CONFIG} "
                     "and edit roots / downloads_dir.")

with open(_CONFIG, "r", encoding="utf-8") as f:
    CFG = json.load(f)
_cfg_mtime = _CONFIG.stat().st_mtime

# Fixed at startup: the watcher is already observing this folder, so changing
# downloads_dir needs a restart of the daemon.
DOWNLOADS = Path(CFG["downloads_dir"]).expanduser().resolve()

def reload_if_changed():
    """Pick up edits made by the dashboard (a separate process) without a
    restart. CFG is updated in place because every module holds a reference
    to this same dict. A half-written or invalid file keeps the old values."""
    global _cfg_mtime
    try:
        mtime = _CONFIG.stat().st_mtime
        if mtime == _cfg_mtime:
            return False
        new = json.loads(_CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    CFG.update(new)
    _cfg_mtime = mtime
    return True

def save(updates):
    """Merge `updates` into config.json (atomically) and into CFG."""
    global _cfg_mtime
    current = json.loads(_CONFIG.read_text(encoding="utf-8"))
    current.update(updates)
    tmp = _CONFIG.with_name(f"config.json.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
    os.replace(tmp, _CONFIG)
    CFG.update(current)
    _cfg_mtime = _CONFIG.stat().st_mtime

_HIDDEN_ATTRS = (getattr(stat, "FILE_ATTRIBUTE_HIDDEN", 0)
                 | getattr(stat, "FILE_ATTRIBUTE_SYSTEM", 0))

def norm(path):
    """Comparable form of a path: absolute, normalized, case-folded on Windows."""
    return os.path.normcase(os.path.abspath(os.path.expanduser(str(path))))

def is_within(path, parent):
    """True if `path` is `parent` or anywhere below it."""
    p, q = norm(path), norm(parent)
    return p == q or p.startswith(q.rstrip(os.sep) + os.sep)

def in_project(path):
    """The organizer's own folder (code, index, database, log) is never a
    destination and its file churn must not feed back into the index."""
    return is_within(path, BASE)

def is_hidden(path):
    """Dotfiles, Office lock files (~$x.docx) and Windows hidden/system files
    such as desktop.ini and Thumbs.db."""
    p = Path(path)
    if p.name.startswith((".", "~$")):
        return True
    try:
        return bool(getattr(p.stat(), "st_file_attributes", 0) & _HIDDEN_ATTRS)
    except OSError:
        return False
