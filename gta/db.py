"""SQLite state (data/state.sqlite): streams, candidates (moments), posts. Thread-safe enough for one process
(one connection + a lock); other processes (CLI) open their own connection, WAL keeps them out of each other's way.

Candidate status flow:
  detected -> extracted -> ready (transcribed, sheet made) -> keep | rejected (Claude triage)
  keep -> edited (final.mp4 rendered) -> queued (posts rows made) -> done (every platform posted or given up)
  any -> failed (reason in `reason`); stale ones (max_age_hours) -> expired
"""
import json
import sqlite3
import threading
import time

from .config import DATA, DB_PATH

_lock = threading.RLock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS streams (
  key TEXT PRIMARY KEY, platform TEXT, channel TEXT, display TEXT, url TEXT, title TEXT, viewers INTEGER,
  lang TEXT, first_seen REAL, last_seen REAL, watching INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS candidates (
  id TEXT PRIMARY KEY, stream_key TEXT, platform TEXT, channel TEXT, display TEXT, viewers INTEGER,
  onset_ts REAL, peak_ts REAL, end_ts REAL, score REAL, stats TEXT, status TEXT, reason TEXT,
  clip_dir TEXT, style TEXT, triage_score REAL, triage TEXT, created REAL, updated REAL);
CREATE INDEX IF NOT EXISTS cand_status ON candidates(status);
CREATE TABLE IF NOT EXISTS posts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, cand_id TEXT, platform TEXT, status TEXT, slot REAL, posted_at REAL,
  url TEXT, error TEXT, attempts INTEGER DEFAULT 0, next_try REAL, style TEXT, views INTEGER, views_at REAL,
  UNIQUE(cand_id, platform));
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""


def conn():
    global _conn
    with _lock:
        if _conn is None:
            _conn = sqlite3.connect(DB_PATH, check_same_thread=False, timeout=30, isolation_level=None)
            _conn.row_factory = sqlite3.Row
            _conn.execute("PRAGMA journal_mode=WAL")
            _conn.executescript(SCHEMA)
            _rebase_clip_dirs(_conn)
        return _conn


def _rebase_clip_dirs(c):
    """The project folder moved (copied to another laptop / drive): point clip_dir at this copy's data/clips."""
    here = str(DATA / "clips")
    for r in c.execute("SELECT id, clip_dir FROM candidates WHERE clip_dir IS NOT NULL AND clip_dir NOT LIKE ?",
                       (here + "%",)).fetchall():
        name = r["clip_dir"].replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        c.execute("UPDATE candidates SET clip_dir=? WHERE id=?", (str(DATA / "clips" / name), r["id"]))


def q(sql, *args):
    with _lock:
        return [dict(r) for r in conn().execute(sql, args).fetchall()]


def one(sql, *args):
    r = q(sql, *args)
    return r[0] if r else None


def x(sql, *args):
    with _lock:
        return conn().execute(sql, args)


def kv_get(k, default=None):
    r = one("SELECT v FROM kv WHERE k=?", k)
    return json.loads(r["v"]) if r else default


def kv_set(k, v):
    x("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", k, json.dumps(v))


def set_status(cid, status, reason=None, **fields):
    sets, args = ["status=?", "updated=?"], [status, time.time()]
    if reason is not None:
        sets.append("reason=?")
        args.append(reason)
    for k, v in fields.items():
        sets.append(f"{k}=?")
        args.append(json.dumps(v) if isinstance(v, (dict, list)) else v)
    x(f"UPDATE candidates SET {', '.join(sets)} WHERE id=?", *args, cid)


def cand(cid):
    c = one("SELECT * FROM candidates WHERE id=?", cid)
    if c:
        for k in ("stats", "triage"):
            c[k] = json.loads(c[k]) if c.get(k) else {}
    return c
