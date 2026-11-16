"""Tiny SQLite store for videos, clips and posts."""
import sqlite3
import threading
from datetime import datetime

from .config import DATA

_lock = threading.Lock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos (
    account TEXT, video_id TEXT, title TEXT, channel TEXT, status TEXT,
    created_at TEXT, PRIMARY KEY (account, video_id)
);
CREATE TABLE IF NOT EXISTS clips (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT, video_id TEXT, video_title TEXT, channel TEXT,
    start REAL, end REAL, teaser_start REAL, teaser_end REAL,
    hook TEXT, context TEXT, title TEXT, caption TEXT, hashtags TEXT,
    score REAL, reason TEXT,
    status TEXT, engine TEXT, raw_path TEXT, final_path TEXT, words_path TEXT,
    error TEXT, created_at TEXT, approved_at TEXT, posted_at TEXT
);
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clip_id INTEGER, platform TEXT, url TEXT, posted_at TEXT
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""


def conn():
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DATA / "clipbot.db", check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.executescript(SCHEMA)
    return _conn


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def q(sql, params=()):
    with _lock:
        cur = conn().execute(sql, params)
        conn().commit()
        return cur


def one(sql, params=()):
    with _lock:
        return conn().execute(sql, params).fetchone()


def all_(sql, params=()):
    with _lock:
        return conn().execute(sql, params).fetchall()


def kv_get(k, default=None):
    r = one("SELECT v FROM kv WHERE k=?", (k,))
    return r["v"] if r else default


def kv_set(k, v):
    q("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, str(v)))


def video_seen(account, video_id) -> bool:
    return one("SELECT 1 FROM videos WHERE account=? AND video_id=?", (account, video_id)) is not None


def add_video(account, video_id, title, channel, status):
    q("INSERT OR IGNORE INTO videos VALUES (?,?,?,?,?,?)",
      (account, video_id, title, channel, status, now()))


def add_clip(**f) -> int:
    f.setdefault("created_at", now())
    cols = ",".join(f)
    marks = ",".join("?" * len(f))
    return q(f"INSERT INTO clips ({cols}) VALUES ({marks})", tuple(f.values())).lastrowid


def update_clip(clip_id, **f):
    sets = ",".join(f"{k}=?" for k in f)
    q(f"UPDATE clips SET {sets} WHERE id=?", (*f.values(), clip_id))


def get_clip(clip_id):
    return one("SELECT * FROM clips WHERE id=?", (clip_id,))


def clips_sent_today(account) -> int:
    today = datetime.now().date().isoformat()
    r = one("SELECT COUNT(*) c FROM clips WHERE account=? AND created_at>=? AND status!='skipped'",
            (account, today))
    return r["c"]
