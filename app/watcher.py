import sys
import queue
import threading
import time
from pathlib import Path

from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import CFG, DOWNLOADS, is_hidden

TEMP_EXT = {e.lower() for e in CFG["temp_extensions"]}

ready_queue = queue.Queue()
_pending = set()
_lock = threading.Lock()

def is_candidate(path):
    p = Path(path)
    if p.parent.resolve() != DOWNLOADS:
        return False
    if is_hidden(p):
        return False
    if p.suffix.lower() in TEMP_EXT:
        return False
    return True

def is_unlocked(path):
    # "r+b" fails if the file vanished; "ab" would silently re-create it empty.
    try:
        with open(path, "r+b"):
            return True
    except (PermissionError, OSError):
        return False

def wait_until_stable(path):
    p = Path(path)
    deadline = time.time() + CFG["max_wait_seconds"]
    last_size, same = -1, 0

    while time.time() < deadline:
        if not p.exists():
            return False
        try:
            size = p.stat().st_size
        except OSError:
            return False

        if size == last_size and size > 0 and is_unlocked(p):
            same += 1
            if same >= CFG["stable_checks"]:
                return True
        else:
            same = 0
        last_size = size
        time.sleep(CFG["poll_interval"])
    return False

def _worker(path):
    try:
        if wait_until_stable(path):
            ready_queue.put(str(path))
    finally:
        with _lock:
            _pending.discard(str(path))

def _submit(path):
    path = str(Path(path).resolve())
    if not is_candidate(path):
        return
    with _lock:
        if path in _pending:
            return
        _pending.add(path)
    threading.Thread(target=_worker, args=(path,), daemon=True).start()

class DownloadHandler(FileSystemEventHandler):
    def on_created(self, event):
        if not event.is_directory:
            _submit(event.src_path)

    def on_moved(self, event):
        if not event.is_directory:
            _submit(event.dest_path)

_roots_queue = queue.Queue()
_roots_worker_started = False

def _roots_worker():
    """Background worker that continuously syncs folder additions/moves in indexed roots."""
    pending_folders = set()
    last_flush = time.time()

    while True:
        try:
            item = _roots_queue.get(timeout=1.0)
            action, path_str = item
            from app import indexer
            if action == "add_folder":
                indexer.add_folder(path_str)
            elif action == "remove_folder":
                indexer.remove_folder(path_str)
            elif action == "file_added":
                p = Path(path_str)
                pending_folders.add(str(p.parent))
        except queue.Empty:
            pass
        except Exception as e:
            print(f"Roots watcher update error: {e}")

        # Flush batched file additions to avoid re-embedding on every single file
        if pending_folders and (time.time() - last_flush >= 2.0 or _roots_queue.empty()):
            from app import indexer
            for f in list(pending_folders):
                try:
                    indexer.add_folder(f)
                except Exception as e:
                    print(f"Error syncing folder '{f}': {e}")
            pending_folders.clear()
            last_flush = time.time()

class RootsHandler(FileSystemEventHandler):
    """Watches destination root folders to detect new folders and file movements in real time."""
    def _is_relevant(self, path):
        p = Path(path)
        inbox = {norm(DOWNLOADS), norm(CFG.get("downloads_dir", ""))}
        try:
            resolved = p.resolve()
            if norm(resolved) in inbox or any(norm(parent) in inbox for parent in resolved.parents):
                return False
        except Exception:
            return False

        ignore = {d.lower() for d in CFG.get("ignore_dirs", [])}
        if any(part.lower() in ignore or part.startswith((".", "~$")) for part in p.parts):
            return False
        return True

    def on_created(self, event):
        if not self._is_relevant(event.src_path):
            return
        if event.is_directory:
            _roots_queue.put(("add_folder", str(event.src_path)))
        else:
            if Path(event.src_path).suffix.lower() not in TEMP_EXT:
                _roots_queue.put(("file_added", str(event.src_path)))

    def on_deleted(self, event):
        if not self._is_relevant(event.src_path):
            return
        if event.is_directory:
            _roots_queue.put(("remove_folder", str(event.src_path)))

    def on_moved(self, event):
        if event.is_directory:
            if self._is_relevant(event.src_path):
                _roots_queue.put(("remove_folder", str(event.src_path)))
            if self._is_relevant(event.dest_path):
                _roots_queue.put(("add_folder", str(event.dest_path)))
        else:
            if self._is_relevant(event.dest_path) and Path(event.dest_path).suffix.lower() not in TEMP_EXT:
                _roots_queue.put(("file_added", str(event.dest_path)))

def start(watch_roots=True):
    if not DOWNLOADS.is_dir():
        raise FileNotFoundError(f"downloads_dir does not exist: {DOWNLOADS}")

    global _roots_worker_started
    if watch_roots and not _roots_worker_started:
        threading.Thread(target=_roots_worker, daemon=True).start()
        _roots_worker_started = True

    observer = Observer()
    observer.schedule(DownloadHandler(), str(DOWNLOADS), recursive=False)

    if watch_roots:
        roots_handler = RootsHandler()
        for root_str in CFG.get("roots", []):
            try:
                root_path = Path(root_str).expanduser().resolve()
                if root_path.is_dir() and norm(root_path) != norm(DOWNLOADS):
                    observer.schedule(roots_handler, str(root_path), recursive=True)
                    print(f"👀 Watching roots for updates: {root_path}")
            except Exception as e:
                print(f"Notice: could not watch root '{root_str}': {e}")

    observer.start()
    return observer

def use_utf8_stdout():
    """When output is redirected (Task Scheduler, `> log.txt`) Windows falls
    back to cp1252 and an emoji or non-Latin filename raises UnicodeEncodeError."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

def report(result):
    if not result:
        return
    status = result.get("status")
    score = result.get("score") or 0.0
    if status == "moved":
        print(f"🚀 MOVED ({score:.3f}): {result['file']} -> {result['folder']}")
    elif status == "dry_run":
        print(f"🧪 DRY RUN ({score:.3f}): Would move {result['file']} -> {result['folder']}")
    elif status == "skipped_low_confidence":
        print(f"🛑 SKIPPED ({score:.3f}): {result['file']} - score too low, left in Downloads."
              f" Best guess: {result.get('folder')}")
    elif status == "ignored_after_undo":
        print(f"⏪ IGNORED: {result['file']} was just undone.")
    elif status == "already_there":
        print(f"📍 ALREADY THERE: {result['file']}")
    elif status == "error_missing_folder":
        print(f"❌ ERROR: predicted folder no longer exists: {result['folder']} (re-index needed)")
    elif status == "error":
        print(f"❌ ERROR: {result['file']}: {result['error']}")
    else:
        print(result)

if __name__ == "__main__":
    from app import notifier
    from app.mover import process

    use_utf8_stdout()
    obs = start()
    print(f"👀 Watching {DOWNLOADS}  (Ctrl+C to stop)")

    if CFG.get("dry_run", True):   # same default as mover.process
        print("🟡 DRY RUN MODE ACTIVE: Files will be logged to database but not moved.")

    try:
        while True:
            try:
                file_path = ready_queue.get(timeout=1)
                result = process(file_path)
                report(result)
                notifier.notify(result)
            except queue.Empty:
                pass
            except Exception as e:
                print(f"⚠ Error processing file: {e}")

    except KeyboardInterrupt:
        print("\nStopping watcher...")
        obs.stop()
    obs.join()
