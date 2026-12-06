import os
import sys
import json
import threading
import numpy as np
import faiss
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import CFG, DATA, DOWNLOADS, is_hidden, norm, reload_if_changed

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
            if key in seen:          # already walked via an overlapping root
                dirnames[:] = []
                continue
            seen.add(key)
            dirnames[:] = [d for d in dirnames
                           if d.lower() not in ignore and not d.startswith(".")]
            yield Path(dirpath), root

def build():
    reload_if_changed()     # roots may have been edited in the dashboard
    folders, name_texts, file_texts, spans = [], [], [], []
    # As written and as resolved, in case downloads_dir is a junction/redirect.
    inbox = {norm(DOWNLOADS), norm(CFG["downloads_dir"])}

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
        return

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
    print(f"indexed {len(manifest)} folders")

def load_index():
    index_path = DATA / "index.faiss"
    manifest_path = DATA / "folder_manifest.json"
    if not index_path.exists() or not manifest_path.exists():
        raise FileNotFoundError("Index not found. Run `python app/indexer.py` first.")
    
    index = faiss.read_index(str(index_path))
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    return index, manifest

def _save(mat, manifest):
    """Atomic write so the router never reads a half-written index."""
    DATA.mkdir(exist_ok=True)
    index = faiss.IndexFlatIP(mat.shape[1])
    index.add(mat)
    # Per-writer temp names: the daemon's background re-index and a CLI
    # `correct` can save at the same time and must not clobber each other.
    tag = f"{os.getpid()}.{threading.get_ident()}.tmp"
    tmp_i = DATA / f"index.faiss.{tag}"
    tmp_m = DATA / f"folder_manifest.json.{tag}"
    faiss.write_index(index, str(tmp_i))
    tmp_m.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    os.replace(tmp_m, DATA / "folder_manifest.json")
    os.replace(tmp_i, DATA / "index.faiss")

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
    if not p.is_dir() or is_hidden(p):
        return False
    inbox = {norm(DOWNLOADS), norm(CFG.get("downloads_dir", ""))}
    if norm(p) in inbox:
        return False

    # Check if folder is within one of the configured roots
    matched_root = None
    for r in CFG.get("roots", []):
        try:
            rp = Path(r).expanduser().resolve()
            if p == rp or rp in p.parents:
                matched_root = rp
                break
        except Exception:
            continue

    ignore = {d.lower() for d in CFG.get("ignore_dirs", [])}
    if matched_root is not None:
        rel = p.relative_to(matched_root)
        if any(part.lower() in ignore or part.startswith(".") for part in rel.parts):
            return False
    else:
        if any(part.lower() in ignore or part.startswith(".") for part in p.parts):
            return False
    return True

def add_folder(folder_path):
    """Dynamically register or refresh a single folder in the vector index."""
    reload_if_changed()
    p = Path(folder_path).resolve()
    if not is_indexable_folder(p):
        return False
    
    key = norm(p)
    try:
        index, manifest = load_index()
    except FileNotFoundError:
        build()
        return True

    existing = next((m for m in manifest if norm(m["path"]) == key), None)
    c, n_files = compute_folder_vector(p)

    mat = index.reconstruct_n(0, index.ntotal)
    if existing is not None:
        mat[existing["id"]] = c
        existing["n_files"] = n_files
    else:
        parent = None
        for root in CFG.get("roots", []):
            try:
                r = Path(root).expanduser().resolve()
                if p == r:
                    parent = None
                    break
                elif r in p.parents:
                    parent = str(p.parent)
                    break
            except Exception:
                continue
        if parent is None and p.parent != p and p.parent.exists():
            parent = str(p.parent)

        new_id = len(manifest)
        manifest.append({
            "id": new_id,
            "path": str(p),
            "parent": parent,
            "n_files": n_files,
        })
        mat = np.vstack([mat, c.reshape(1, -1)]) if mat.shape[0] > 0 else c.reshape(1, -1)

    _save(mat.astype("float32"), manifest)
    print(f"Index updated: synced folder '{p}'")
    return True

def remove_folder(folder_path):
    """Remove a deleted folder from the manifest and index."""
    key = norm(folder_path)
    try:
        index, manifest = load_index()
    except Exception:
        return False

    idx_to_remove = None
    for i, m in enumerate(manifest):
        if norm(m["path"]) == key:
            idx_to_remove = i
            break

    if idx_to_remove is None:
        return False

    mat = index.reconstruct_n(0, index.ntotal)
    mat = np.delete(mat, idx_to_remove, axis=0)
    manifest.pop(idx_to_remove)
    for i, m in enumerate(manifest):
        m["id"] = i

    _save(mat.astype("float32"), manifest)
    print(f"Index updated: removed folder '{folder_path}'")
    return True

def update_centroid(folder_path, vec):
    """Nudge one folder's centroid toward a correction vector. If new, registers it."""
    try:
        index, manifest = load_index()
    except FileNotFoundError:
        build()
        index, manifest = load_index()

    key = norm(folder_path)
    row = next((m for m in manifest if norm(m["path"]) == key), None)
    if row is None:
        p = Path(folder_path).resolve()
        if not p.is_dir():
            return False
        return add_folder(p)

    mat = index.reconstruct_n(0, index.ntotal)
    n = max(1, min(row["n_files"], CFG.get("max_files_per_folder", 20)))
    a = 1.0 / (n + 1)
    c = (1 - a) * mat[row["id"]] + a * vec
    mat[row["id"]] = c / np.linalg.norm(c)
    row["n_files"] += 1
    _save(mat.astype("float32"), manifest)
    return True

def update_folder_on_file(file_path):
    """Nudge a folder's centroid when a new file appears inside it."""
    p = Path(file_path)
    folder = p.parent
    if not is_indexable_folder(folder):
        return False
    if is_hidden(p) or not p.is_file():
        return False
    stem_txt = clean(p.stem)
    if not stem_txt:
        return False
    vec = embed([stem_txt])[0]
    return update_centroid(folder, vec)

if __name__ == "__main__":
    build()