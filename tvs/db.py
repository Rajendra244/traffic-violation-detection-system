"""SQLite access. Every thread and every web request uses its own connection."""
import json
import sqlite3
from datetime import datetime

from flask import g

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS admins (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_login TEXT
);
CREATE TABLE IF NOT EXISTS cameras (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    location TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL DEFAULT 'none',   -- none, webcam, rtsp, file
    source TEXT NOT NULL DEFAULT '',
    counting_line TEXT,                         -- JSON [[x,y],[x,y]], values 0..1
    lanes TEXT NOT NULL DEFAULT '[]',           -- JSON [{points:[[x,y]..], arrow:[[x,y],[x,y]]}]
    reference_frame TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS videos (
    id INTEGER PRIMARY KEY,
    camera_id INTEGER NOT NULL REFERENCES cameras(id),
    original_name TEXT NOT NULL,
    stored_name TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    uploaded_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'uploaded',    -- uploaded, queued, processing, done, stopped, failed
    progress REAL NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT '',
    width INTEGER, height INTEGER, fps REAL, frames INTEGER,
    thumbnail TEXT,
    processed_name TEXT,
    processing_fps REAL,
    helmet_checked INTEGER NOT NULL DEFAULT 0,
    direction_checked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS detections (          -- one row per tracked vehicle
    id INTEGER PRIMARY KEY,
    camera_id INTEGER NOT NULL REFERENCES cameras(id),
    video_id INTEGER REFERENCES videos(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL,
    category TEXT NOT NULL,
    confidence REAL NOT NULL,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    counted INTEGER NOT NULL DEFAULT 0,          -- crossed the counting line
    count_direction TEXT                         -- 'A' or 'B' side it moved to
);
CREATE TABLE IF NOT EXISTS violations (
    id INTEGER PRIMARY KEY,
    code TEXT UNIQUE,
    type TEXT NOT NULL,
    category TEXT NOT NULL,
    camera_id INTEGER NOT NULL REFERENCES cameras(id),
    video_id INTEGER REFERENCES videos(id) ON DELETE CASCADE,
    track_id INTEGER NOT NULL,
    confidence REAL NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    occurred_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Pending' CHECK (status IN ('Pending','Verified','Dismissed')),
    notes TEXT NOT NULL DEFAULT '',
    reviewed_by TEXT,
    reviewed_at TEXT
);
CREATE TABLE IF NOT EXISTS evidence (
    id INTEGER PRIMARY KEY,
    violation_id INTEGER NOT NULL REFERENCES violations(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,                          -- scene, vehicle
    file_name TEXT NOT NULL,
    captured_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS learned_directions (  -- automatic lane directions, see engine/flow.py
    id INTEGER PRIMARY KEY,
    camera_id INTEGER NOT NULL REFERENCES cameras(id) ON DELETE CASCADE,
    video_id INTEGER REFERENCES videos(id) ON DELETE CASCADE,   -- empty for live monitoring
    cells TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_detections_seen ON detections(first_seen);
CREATE INDEX IF NOT EXISTS ix_detections_video ON detections(video_id);
CREATE INDEX IF NOT EXISTS ix_violations_when ON violations(occurred_at);
CREATE INDEX IF NOT EXISTS ix_violations_status ON violations(status);
CREATE INDEX IF NOT EXISTS ix_evidence_violation ON evidence(violation_id);
"""


# Columns added after the first version. Existing databases get them at the next start.
NEW_COLUMNS = {
    "detections": {"plate": "TEXT", "plate_confidence": "REAL"},
    "violations": {"plate": "TEXT", "plate_confidence": "REAL", "plate_by": "TEXT"},
    "cameras": {"solid_lines": "TEXT NOT NULL DEFAULT '[]'"},      # JSON [[[x,y],[x,y]], ...]
    "videos": {"plates_checked": "INTEGER NOT NULL DEFAULT 0"},
}


def connect():
    con = sqlite3.connect(config.DATA_DIR / "traffic.db", timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init():
    con = connect()
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(SCHEMA)
    for table, columns in NEW_COLUMNS.items():
        present = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
        for name, kind in columns.items():
            if name not in present:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    # Work that was running when the program last closed cannot be resumed.
    con.execute("UPDATE videos SET status='stopped', message='The program closed during analysis.' "
                "WHERE status IN ('queued','processing')")
    con.commit()
    con.close()


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


def close_db(_error=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


def rows(sql, args=()):
    return get_db().execute(sql, args).fetchall()


def one(sql, args=()):
    return get_db().execute(sql, args).fetchone()


def run(sql, args=()):
    con = get_db()
    cur = con.execute(sql, args)
    con.commit()
    return cur.lastrowid


def stamp(moment=None):
    return (moment or datetime.now()).strftime("%Y-%m-%d %H:%M:%S")


def load_settings(con):
    """Defaults, overridden by whatever the administrator has saved."""
    values = {name: spec[0] for name, spec in config.SETTINGS.items()}
    for row in con.execute("SELECT name, value FROM settings"):
        if row["name"] in values:
            values[row["name"]] = type(values[row["name"]])(float(row["value"]))
    return values


def road_setup(camera):
    line = json.loads(camera["counting_line"]) if camera["counting_line"] else None
    return {"line": line, "lanes": json.loads(camera["lanes"] or "[]"),
            "solid": json.loads(camera["solid_lines"] or "[]")}


def learned_directions(con, camera_id, without_video=None):
    from .engine.flow import combine
    rows = con.execute("SELECT cells FROM learned_directions WHERE camera_id=? AND video_id IS NOT ?",
                       (camera_id, without_video)) if without_video else \
        con.execute("SELECT cells FROM learned_directions WHERE camera_id=?", (camera_id,))
    return combine(json.loads(r["cells"]) for r in rows)


def save_directions(con, camera_id, video_id, cells):
    """One row for each video, and one that grows for live monitoring."""
    from .engine.flow import combine
    if video_id is None:
        old = con.execute("SELECT cells FROM learned_directions WHERE camera_id=? AND video_id IS NULL",
                          (camera_id,)).fetchone()
        cells = combine([json.loads(old["cells"]) if old else {}, cells])
        con.execute("DELETE FROM learned_directions WHERE camera_id=? AND video_id IS NULL", (camera_id,))
    else:
        con.execute("DELETE FROM learned_directions WHERE video_id=?", (video_id,))
    con.execute("INSERT INTO learned_directions (camera_id, video_id, cells) VALUES (?,?,?)",
                (camera_id, video_id, json.dumps(cells)))
    con.commit()
