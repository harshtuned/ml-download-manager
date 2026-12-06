import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "organizer.db"

def _run(sql, args=(), fetch=None):
    DB_PATH.parent.mkdir(exist_ok=True)
    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.row_factory = sqlite3.Row
        cur = conn.execute(sql, args)
        conn.commit()
        if fetch == "one":
            return cur.fetchone()
        if fetch == "all":
            return cur.fetchall()
        return cur.lastrowid

def init():
    _run("""
        CREATE TABLE IF NOT EXISTS moves (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL,
            filename TEXT NOT NULL,
            src_path TEXT NOT NULL,
            dest_path TEXT,
            predicted_folder TEXT,
            score REAL,
            status TEXT NOT NULL,
            corrected_folder TEXT
        )
    """)

def log(filename, src, dest, predicted, score, status):
    return _run(
        "INSERT INTO moves (ts, filename, src_path, dest_path, predicted_folder,"
        " score, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (datetime.now().isoformat(timespec="seconds"), filename, src, dest,
         predicted, score, status),
    )

def last_moved():
    return _run(
        "SELECT * FROM moves WHERE status='moved' ORDER BY id DESC LIMIT 1",
        fetch="one",
    )

def set_status(row_id, status):
    now = datetime.now().isoformat(timespec="seconds")
    _run("UPDATE moves SET status=?, ts=? WHERE id=?", (status, now, row_id))

def set_undone(row_id, restored_path):
    """src_path is updated to where the file was actually restored: undo may
    have to rename it to avoid a clash, and both recently_undone() and
    mover.correct() look the file up by src_path."""
    now = datetime.now().isoformat(timespec="seconds")
    _run("UPDATE moves SET status='undone', ts=?, src_path=? WHERE id=?",
         (now, restored_path, row_id))

def set_correction(row_id, folder):
    _run("UPDATE moves SET corrected_folder=? WHERE id=?", (folder, row_id))

def recent(n=50):
    return _run("SELECT * FROM moves ORDER BY id DESC LIMIT ?", (n,), fetch="all")

def recently_undone(src_path, seconds=60):
    row = _run(
        "SELECT ts FROM moves WHERE src_path=? AND status='undone'"
        " ORDER BY id DESC LIMIT 1",
        (src_path,), fetch="one",
    )
    if not row:
        return False
    age = datetime.now() - datetime.fromisoformat(row["ts"])
    return age < timedelta(seconds=seconds)

def recently_placed(paths, seconds=600):
    """The subset of `paths` (compared normalized) that the organizer itself
    moved there in the last `seconds`: the roots watcher must not learn from
    those again (a correction has already nudged the centroid, and an
    automatic move would only reinforce the model's own guess)."""
    import os
    since = (datetime.now() - timedelta(seconds=seconds)).isoformat(timespec="seconds")
    rows = _run("SELECT dest_path FROM moves WHERE dest_path IS NOT NULL AND ts >= ?"
                " AND status IN ('moved', 'corrected')", (since,), fetch="all")
    placed = {os.path.normcase(os.path.abspath(r["dest_path"])) for r in rows}
    return {p for p in paths if os.path.normcase(os.path.abspath(str(p))) in placed}

def counts():
    """Number of rows per status, without loading every row."""
    rows = _run("SELECT status, COUNT(*) AS n FROM moves GROUP BY status", fetch="all")
    return {r["status"]: r["n"] for r in rows}

def get(row_id):
    return _run("SELECT * FROM moves WHERE id=?", (row_id,), fetch="one")

def mark_corrected(row_id, folder, dest):
    # ts is bumped like set_status() does, so recently_placed() sees the move.
    now = datetime.now().isoformat(timespec="seconds")
    _run(
        "UPDATE moves SET corrected_folder=?, dest_path=?, status='corrected', ts=?"
        " WHERE id=?",
        (folder, dest, now, row_id),
    )