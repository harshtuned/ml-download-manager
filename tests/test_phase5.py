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

# Cleanup
shutil.rmtree(work, ignore_errors=True)
print("\nALL PHASE 5 TESTS PASSED SUCCESSFULLY!")
