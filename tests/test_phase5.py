"""Unit test for Phase 5 continuous index update & active learning pipeline.
Tests dynamic folder creation, deletion, centroid nudging, and root sync.
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
import numpy as np

PROJECT = Path(__file__).resolve().parent.parent
work = Path(tempfile.mkdtemp(prefix="phase5_test_"))
proj = work / "proj"
tree = work / "tree"
inbox = tree / "Inbox"

shutil.copytree(PROJECT / "app", proj / "app",
                ignore=shutil.ignore_patterns("__pycache__"))

(tree / "Courses/Data Structures").mkdir(parents=True)
(tree / "Courses/Machine Learning").mkdir(parents=True)
inbox.mkdir(parents=True)

(tree / "Courses/Data Structures/trees.txt").write_text("binary search tree avl btree")
(tree / "Courses/Machine Learning/regression.txt").write_text("linear regression gradient descent")

cfg = json.loads((PROJECT / "config.example.json").read_text(encoding="utf-8"))
cfg.update(
    roots=[str(tree)],
    downloads_dir=str(inbox).replace("\\", "/"),
    confidence_threshold=0.5,
    dry_run=False,
    notifications=False
)
(proj / "config.json").write_text(json.dumps(cfg), encoding="utf-8")

os.chdir(work)
sys.path.insert(0, str(proj))

from app import config, indexer, router

print("--- Testing Phase 5: Continuous Index Update Pipeline ---")

# Step 1: Initial Build
indexer.build()
idx, manifest = indexer.load_index()
initial_count = len(manifest)
print(f"Initial indexed folders count: {initial_count}")
assert initial_count == 4, f"Expected 4 folders, got {initial_count}"

# Step 2: Dynamic Folder Addition
new_folder = tree / "Courses/Operating Systems"
new_folder.mkdir(parents=True)
(new_folder / "deadlocks.txt").write_text("deadlock avoidance bankers algorithm mutual exclusion")

ok = indexer.add_folder(new_folder)
assert ok, "add_folder returned False"

idx, manifest = indexer.load_index()
assert len(manifest) == initial_count + 1, f"Expected {initial_count + 1} folders in manifest"
assert idx.ntotal == initial_count + 1, f"Expected {initial_count + 1} vectors in FAISS"

os_entry = next((m for m in manifest if config.norm(m["path"]) == config.norm(new_folder)), None)
assert os_entry is not None, "Newly added folder missing from manifest"
print(f"PASS: Dynamically added new folder '{new_folder.name}' (ID: {os_entry['id']})")

# Step 3: Test that Router immediately matches query to newly added folder without full rebuild
dest, score = router.route(str(new_folder / "deadlocks.txt"))
assert config.norm(dest) == config.norm(new_folder), f"Expected match to {new_folder}, got {dest}"
print(f"PASS: Router matched new folder immediately: {dest} (score: {score:.3f})")

# Step 4: Active Centroid Nudging
dummy_vec = indexer.embed(["memory paging virtual memory"])[0]
nudge_ok = indexer.update_centroid(new_folder, dummy_vec)
assert nudge_ok, "update_centroid failed"
idx, manifest = indexer.load_index()
os_entry = next(m for m in manifest if config.norm(m["path"]) == config.norm(new_folder))
assert os_entry["n_files"] >= 1, "n_files not incremented on centroid update"
print("PASS: Centroid nudged and saved atomically")

# Step 5: Dynamic Folder Removal
remove_ok = indexer.remove_folder(new_folder)
assert remove_ok, "remove_folder returned False"
idx, manifest = indexer.load_index()
assert len(manifest) == initial_count, f"Expected {initial_count} after removal"
assert idx.ntotal == initial_count, f"Expected {initial_count} vectors after removal"
assert not any(config.norm(m["path"]) == config.norm(new_folder) for m in manifest), "Folder still in manifest"
print("PASS: Dynamically removed folder from index and renumbered IDs")

# --- Review fixes --------------------------------------------------------------
import subprocess
import threading
import time
from watchdog.events import FileDeletedEvent
from app import database, watcher
database.init()

def entry(folder):
    _, man = indexer.load_index()
    return next((m for m in man if config.norm(m["path"]) == config.norm(folder)), None)

# Step 6: the roots watcher runs at all (was: NameError 'norm')
handler = watcher.RootsHandler()
assert handler._is_relevant(str(tree / "Courses/Data Structures/x.txt")), "tree path should be relevant"
assert not handler._is_relevant(str(proj / "data/index.faiss")), "project files must be ignored"
print("PASS: roots watcher filters events (no NameError), ignores the project folder")

# Step 7: a root that contains the project never indexes the project itself
saved_roots = list(indexer.CFG["roots"])
indexer.CFG["roots"] = [str(work)]
assert not indexer.is_indexable_folder(proj / "app"), "project folder must not be indexable"
assert not any(config.in_project(f) for f, _ in indexer.iter_folders()), "walk entered the project"
indexer.CFG["roots"] = saved_roots
print("PASS: project folder excluded from destinations")

# Step 8: deleting a folder (reported as a *file* deletion on Windows) drops it
# and its subfolders
gone = tree / "Courses/Networks"
(gone / "TCP").mkdir(parents=True)
(gone / "TCP/congestion.txt").write_text("tcp reno")
assert indexer.add_folder(gone) and indexer.add_folder(gone / "TCP")
shutil.rmtree(gone)
handler.on_deleted(FileDeletedEvent(str(gone)))
action = watcher._roots_queue.get_nowait()
assert action == ("remove_folder", str(gone)), action
watcher._flush({action[1]}, set(), set())
assert entry(gone) is None and entry(gone / "TCP") is None, "folder or subfolder left in index"
print("PASS: deleted folder and its subfolders removed from index")

# Step 9: new files nudge the existing centroid (keeping learned corrections);
# files the organizer placed itself are skipped
ds = tree / "Courses/Data Structures"
before = entry(ds)["n_files"]
(ds / "red_black_tree_rotations.txt").write_text("x")
watcher._flush(set(), set(), {str(ds / "red_black_tree_rotations.txt")})
assert entry(ds)["n_files"] == before + 1, "new file did not nudge its folder"
placed = ds / "heap_sort.txt"
placed.write_text("x")
database.log(placed.name, str(inbox / placed.name), str(placed), str(ds), 0.9, "moved")
watcher._flush(set(), set(), {str(placed)})
assert entry(ds)["n_files"] == before + 1, "organizer's own move was learned again"
print("PASS: new files nudge centroids; organizer's own moves are not re-learned")

# Step 10: an incrementally added child is reachable by the router's descent
child = tree / "Courses/Data Structures/Graphs"
child.mkdir()
(child / "dijkstra_shortest_path.txt").write_text("x")
assert indexer.add_folder(child)
router._ensure_loaded()
kids = router._children.get(config.norm(ds), [])
assert entry(child)["id"] in kids, "new child folder not linked under its parent"
print("PASS: incrementally added folder linked under its parent for descent")

# Step 11: concurrent updates are not lost (threads), and the lock holds across processes
ml = tree / "Courses/Machine Learning"
n0 = entry(ml)["n_files"]
vec = indexer.embed(["neural network"])[0]
ts = [threading.Thread(target=indexer.update_centroid, args=(ml, vec)) for _ in range(8)]
[t.start() for t in ts]
[t.join() for t in ts]
assert entry(ml)["n_files"] == n0 + 8, f"lost updates: {entry(ml)['n_files'] - n0} of 8"
holder = subprocess.Popen([sys.executable, "-c",
    "import sys,time; sys.path.insert(0, sys.argv[1]); from app import indexer\n"
    "with indexer.index_lock():\n print('locked', flush=True); time.sleep(1.5)", str(proj)],
    stdout=subprocess.PIPE, text=True)
assert holder.stdout.readline().strip() == "locked"
t0 = time.time()
indexer.load_index()
waited = time.time() - t0
holder.wait()
assert waited > 0.8, f"load_index did not wait for the other process ({waited:.2f}s)"
print(f"PASS: no lost updates; index lock held across processes (waited {waited:.1f}s)")

# Cleanup
os.chdir(tempfile.gettempdir())
shutil.rmtree(work, ignore_errors=True)
print("\nALL PHASE 5 TESTS PASSED SUCCESSFULLY!")
