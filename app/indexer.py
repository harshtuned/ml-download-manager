import os
import sys
import json
import threading
import time
from contextlib import contextmanager
import numpy as np
import faiss
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import (CFG, DATA, DOWNLOADS, in_project, is_hidden, is_within, norm,
                        reload_if_changed)

INDEX_PATH = DATA / "index.faiss"
MANIFEST_PATH = DATA / "folder_manifest.json"
BUILT_MARKER = DATA / "index.built"     # touched by every successful full build

# Loaded on first use: importing torch + the model takes seconds, and undo,
# list and the notification buttons never need it.
_model = None
_model_lock = threading.Lock()

def embed(texts):
    global _model
    if not texts:
        return None
    with _model_lock:
        if _model is None:
            from sentence_transformers import SentenceTransformer
            print(f"Loading SentenceTransformer model: {CFG['model_name']}...")
            _model = SentenceTransformer(CFG["model_name"])
    return _model.encode(texts, show_progress_bar=False, normalize_embeddings=True)

# --------------------------------------------------------------------------
# Index lock. The daemon (roots watcher, nightly build) and the dashboard
# (corrections) are separate processes that all read-modify-write the same
# index. Without a lock one writer's update silently overwrites another's,
# and a reader can see a new manifest next to an old index.
# --------------------------------------------------------------------------

_thread_lock = threading.RLock()
_lock_depth = 0
_lock_fh = None
LOCK_TIMEOUT = 120

if os.name == "nt":
    import msvcrt

    def _try_lock(fh):
        fh.seek(0)
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False

    def _unlock(fh):
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _try_lock(fh):
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False

    def _unlock(fh):
        fcntl.flock(fh, fcntl.LOCK_UN)

@contextmanager
def index_lock():
    """Exclusive across threads and processes; re-entrant within a thread.
    The OS drops the lock if the holder crashes."""
    global _lock_depth, _lock_fh
    with _thread_lock:
        if _lock_depth == 0:
            DATA.mkdir(exist_ok=True)
            fh = open(DATA / "index.lock", "a+b")
            deadline = time.time() + LOCK_TIMEOUT
            while not _try_lock(fh):
                if time.time() > deadline:
                    fh.close()
                    raise TimeoutError("index is locked by another process")
                time.sleep(0.05)
            _lock_fh = fh
        _lock_depth += 1
        try:
            yield
        finally:
            _lock_depth -= 1
            if _lock_depth == 0:
                try:
                    _unlock(_lock_fh)
                finally:
                    _lock_fh.close()
                    _lock_fh = None

# --------------------------------------------------------------------------
# Folder text
# --------------------------------------------------------------------------

def expand(text):
    return CFG.get("aliases", {}).get(text.lower(), text)

def clean(text):
    return text.replace("_", " ").replace("-", " ")

def sample_files(folder):
    limit = CFG.get("max_files_per_folder", 20)
    files = []
    for entry in folder.iterdir():
        if entry.is_file() and not is_hidden(entry):
            files.append(entry)
            if len(files) >= limit:
                break
    return files

def folder_text(folder):
    parts = folder.parts[-2:]
    return ", ".join(expand(p) for p in reversed(parts))

def iter_folders():
    # Windows names are case-insensitive: C:\ has "$Recycle.Bin", not "$RECYCLE.BIN".
    ignore = {d.lower() for d in CFG["ignore_dirs"]}
    seen = set()
    for root in CFG["roots"]:
        root = Path(root).expanduser()

        if not root.exists():
            continue

        for dirpath, dirnames, _ in os.walk(root, onerror=lambda e: None):
            key = norm(dirpath)
            if key in seen or in_project(dirpath):   # overlapping root / our own folder
                dirnames[:] = []
                continue
            seen.add(key)
            dirnames[:] = [d for d in dirnames
                           if d.lower() not in ignore and not d.startswith(".")]
            yield Path(dirpath), root

def _inbox():
    # As written and as resolved, in case downloads_dir is a junction/redirect.
    return {norm(DOWNLOADS), norm(CFG.get("downloads_dir", ""))}

# --------------------------------------------------------------------------
# Full build
# --------------------------------------------------------------------------

def build():
    reload_if_changed()     # roots may have been edited in the dashboard
    folders, name_texts, file_texts, spans = [], [], [], []
    inbox = _inbox()

    for folder, root in iter_folders():
        # The downloads folder is the source, never a destination. Its centroid
        # would be built from unsorted downloads and attract every new file.
        if norm(folder) in inbox:
            continue
        try:
            files = sample_files(folder)
        except (PermissionError, OSError):
            continue
        start = len(file_texts)
        file_texts.extend(clean(f.stem) for f in files)
        spans.append((start, len(file_texts)))
        name_texts.append(folder_text(folder))
        folders.append((folder, root, len(files)))

    if not folders:
        print("no folders found under the configured roots; index not written")
        return False

    print(f"found {len(folders)} folders, embedding...")
    name_vecs = embed(name_texts)
    file_vecs = embed(file_texts) if file_texts else None

    w = CFG["name_weight"]
    manifest, vectors = [], []
    for i, ((folder, root, n), (a, b)) in enumerate(zip(folders, spans)):
        if b > a and file_vecs is not None:
            c = w * name_vecs[i] + (1 - w) * file_vecs[a:b].mean(axis=0)
        else:
            c = name_vecs[i]
        c = c / np.linalg.norm(c)
        manifest.append({
            "id": i,
            "path": str(folder),
            "parent": str(folder.parent) if folder != root else None,
            "n_files": n,
        })
        vectors.append(c)

    _save(np.vstack(vectors).astype("float32"), manifest)
    BUILT_MARKER.write_text(str(time.time()), encoding="utf-8")
    print(f"indexed {len(manifest)} folders")
    return True

def last_full_build():
    """Time of the last successful full build (falls back to the index's age)."""
    for p in (BUILT_MARKER, INDEX_PATH):
        try:
            return p.stat().st_mtime
        except OSError:
            pass
    return None

# --------------------------------------------------------------------------
# Load / save
# --------------------------------------------------------------------------

def index_exists():
    return INDEX_PATH.exists() and MANIFEST_PATH.exists()

def load_index():
    with index_lock():
        if not index_exists():
            raise FileNotFoundError("Index not found. Run `python app/indexer.py` first.")
        index = faiss.read_index(str(INDEX_PATH))
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    return index, manifest

def _save(mat, manifest):
    """Atomic write so the router never reads a half-written index."""
    with index_lock():
        DATA.mkdir(exist_ok=True)
        index = faiss.IndexFlatIP(mat.shape[1])
        index.add(mat)
        tag = f"{os.getpid()}.{threading.get_ident()}.tmp"
        tmp_i = DATA / f"index.faiss.{tag}"
        tmp_m = DATA / f"folder_manifest.json.{tag}"
        faiss.write_index(index, str(tmp_i))
        tmp_m.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        os.replace(tmp_m, MANIFEST_PATH)
        os.replace(tmp_i, INDEX_PATH)

def _matrix(index):
    return index.reconstruct_n(0, index.ntotal)

def _find(manifest, folder):
    key = norm(folder)
    return next((m for m in manifest if norm(m["path"]) == key), None)

# --------------------------------------------------------------------------
# Incremental updates
# --------------------------------------------------------------------------

def compute_folder_vector(folder):
    """Compute semantic centroid vector for a single folder."""
    folder = Path(folder)
    try:
        files = sample_files(folder)
    except (PermissionError, OSError):
        files = []
    name_txt = folder_text(folder)
    name_vec = embed([name_txt])[0]
    if files:
        file_texts = [clean(f.stem) for f in files]
        file_vecs = embed(file_texts)
        w = CFG.get("name_weight", 0.3)
        c = w * name_vec + (1 - w) * file_vecs.mean(axis=0)
    else:
        c = name_vec
    c = c / np.linalg.norm(c)
    return c, len(files)

def is_indexable_folder(folder_path):
    """Verify if a path is eligible to be indexed as a destination folder."""
    p = Path(folder_path).resolve()
    if not p.is_dir() or is_hidden(p) or in_project(p):
        return False
    if norm(p) in _inbox():
        return False

    return not is_ignored(p)

def parts_below_root(path):
    """Path components below the configured root containing `path` (all of
    them if none does). Ignore rules apply only here: a root that itself lives
    under, say, AppData or a dot-folder must still be usable."""
    p = Path(path)
    for r in CFG.get("roots", []):
        try:
            rp = Path(r).expanduser().resolve()
        except OSError:
            continue
        if is_within(p, rp):
            return Path(os.path.relpath(p, rp)).parts if norm(p) != norm(rp) else ()
    return p.parts

def is_ignored(path, prefixes=(".",)):
    ignore = {d.lower() for d in CFG.get("ignore_dirs", [])}
    return any(part.lower() in ignore or part.startswith(prefixes)
               for part in parts_below_root(path))

def _parent_of(p):
    """None for a configured root (top of the routing tree), else its parent."""
    for r in CFG.get("roots", []):
        try:
            if norm(Path(r).expanduser().resolve()) == norm(p):
                return None
        except OSError:
            continue
    return str(p.parent) if p.parent != p else None

def _upsert(mat, manifest, p, c, n_files):
    """Insert or replace folder `p`'s vector; returns the new matrix."""
    existing = _find(manifest, p)
    if existing is not None:
        mat[existing["id"]] = c
        existing["n_files"] = n_files
        return mat
    manifest.append({"id": len(manifest), "path": str(p), "parent": _parent_of(p),
                     "n_files": n_files})
    return np.vstack([mat, c.reshape(1, -1)]) if mat.shape[0] else c.reshape(1, -1)

def _nudge(old, vec, n_files):
    n = max(1, min(n_files, CFG.get("max_files_per_folder", 20)))
    a = 1.0 / (n + 1)
    c = (1 - a) * old + a * vec
    return c / np.linalg.norm(c)

def add_folder(folder_path):
    """Dynamically register or refresh a single folder in the vector index."""
    reload_if_changed()
    p = Path(folder_path).resolve()
    if not is_indexable_folder(p):
        return False
    if not index_exists():
        return build()

    c, n_files = compute_folder_vector(p)       # slow part, outside the lock
    with index_lock():
        index, manifest = load_index()
        mat = _upsert(_matrix(index), manifest, p, c, n_files)
        _save(mat.astype("float32"), manifest)
    print(f"Index updated: synced folder '{p}'")
    return True

def remove_folders(folder_paths):
    """Drop deleted folders, and everything below them, from the index.
    Paths that are not indexed folders are ignored (on Windows a deleted
    folder is reported as a deleted file, so callers pass every deletion)."""
    keys = [norm(f) for f in folder_paths]
    if not keys or not index_exists():
        return 0
    with index_lock():
        try:
            index, manifest = load_index()
        except FileNotFoundError:
            return 0
        drop = [i for i, m in enumerate(manifest)
                if any(is_within(m["path"], k) for k in keys)]
        if not drop:
            return 0
        mat = np.delete(_matrix(index), drop, axis=0)
        drop_set = set(drop)
        manifest = [m for i, m in enumerate(manifest) if i not in drop_set]
        for i, m in enumerate(manifest):
            m["id"] = i
        _save(mat.astype("float32"), manifest)
    print(f"Index updated: removed {len(drop)} folder(s) under {', '.join(map(str, folder_paths))}")
    return len(drop)

def remove_folder(folder_path):
    return remove_folders([folder_path]) > 0

def update_centroid(folder_path, vec):
    """Nudge one folder's centroid toward a correction vector. If new, registers it."""
    if not index_exists():
        build()
    with index_lock():
        index, manifest = load_index()
        row = _find(manifest, folder_path)
        if row is not None:
            mat = _matrix(index)
            mat[row["id"]] = _nudge(mat[row["id"]], vec, row["n_files"])
            row["n_files"] += 1
            _save(mat.astype("float32"), manifest)
            return True
    p = Path(folder_path).resolve()
    return add_folder(p) if p.is_dir() else False

def sync_files(file_paths):
    """Learn from files that appeared in indexed folders: each new file nudges
    its folder's centroid (keeping earlier corrections, unlike a recompute),
    and a folder seen for the first time is indexed. Embeds outside the lock
    and saves once. Returns the number of folders touched."""
    reload_if_changed()
    by_folder = {}
    for fp in file_paths:
        p = Path(fp)
        if is_hidden(p) or not p.is_file():
            continue
        folder = p.parent.resolve()
        if is_indexable_folder(folder):
            by_folder.setdefault(norm(folder), (folder, []))[1].append(p)
    if not by_folder:
        return 0
    if not index_exists():
        build()
        return len(by_folder)

    _, manifest = load_index()
    known = {norm(m["path"]) for m in manifest}
    updates = []
    for key, (folder, files) in by_folder.items():
        if key in known:
            texts = [t for t in (clean(f.stem).strip() for f in files) if t]
            if texts:
                updates.append((folder, "nudge", embed(texts)))
        else:
            updates.append((folder, "add", compute_folder_vector(folder)))
    if not updates:
        return 0

    with index_lock():
        index, manifest = load_index()
        mat = _matrix(index)
        for folder, kind, data in updates:
            row = _find(manifest, folder)
            if kind == "nudge":
                if row is None:         # removed meanwhile
                    continue
                for v in data:
                    mat[row["id"]] = _nudge(mat[row["id"]], v, row["n_files"])
                    row["n_files"] += 1
            else:
                mat = _upsert(mat, manifest, folder, *data)
        _save(mat.astype("float32"), manifest)
    print(f"Index updated: learned from new files in {len(updates)} folder(s)")
    return len(updates)

if __name__ == "__main__":
    build()
