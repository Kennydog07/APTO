"""SQLite storage: series, episodes, topics, costs, logs and uploads."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from contextlib import contextmanager

from .config import DB_FILE

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS series (
    id INTEGER PRIMARY KEY,
    slug TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    created REAL
);
CREATE TABLE IF NOT EXISTS topics (
    id INTEGER PRIMARY KEY,
    series_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    angle TEXT,
    search_query TEXT,
    status TEXT DEFAULT 'suggested',   -- suggested | approved | rejected | used
    created REAL
);
CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY,
    series_id INTEGER NOT NULL,
    number INTEGER,
    topic TEXT NOT NULL,
    format TEXT NOT NULL,              -- short | standard | extended
    parent_id INTEGER,                 -- for Shorts made from a long episode
    status TEXT DEFAULT 'queued',      -- queued | running | failed | review | ready | approved | rejected | published
    stage TEXT DEFAULT 'research',
    progress REAL DEFAULT 0,
    message TEXT,
    attempts INTEGER DEFAULT 0,
    title TEXT,
    video_path TEXT,
    thumb_path TEXT,
    meta TEXT DEFAULT '{}',            -- json: qc report, seo, review reasons...
    youtube_id TEXT,
    youtube_url TEXT,
    publish_at TEXT,
    cost REAL DEFAULT 0,
    created REAL,
    updated REAL
);
CREATE TABLE IF NOT EXISTS costs (
    id INTEGER PRIMARY KEY,
    episode_id INTEGER,
    kind TEXT,
    detail TEXT,
    usd REAL,
    ts REAL
);
CREATE TABLE IF NOT EXISTS logs (
    id INTEGER PRIMARY KEY,
    episode_id INTEGER,
    level TEXT,
    message TEXT,
    ts REAL
);
"""


def conn() -> sqlite3.Connection:
    c = getattr(_local, "conn", None)
    if c is None:
        c = sqlite3.connect(DB_FILE, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        _local.conn = c
    return c


def q(sql: str, *args) -> list[dict]:
    return [dict(r) for r in conn().execute(sql, args).fetchall()]


def one(sql: str, *args) -> dict | None:
    r = conn().execute(sql, args).fetchone()
    return dict(r) if r else None


def run(sql: str, *args) -> int:
    cur = conn().execute(sql, args)
    return cur.lastrowid


# ---------------------------------------------------------------- helpers
def log(level: str, message: str, episode_id: int | None = None) -> None:
    run("INSERT INTO logs(episode_id, level, message, ts) VALUES (?,?,?,?)",
        episode_id, level, message[:4000], time.time())


def add_cost(episode_id: int | None, kind: str, detail: str, usd: float) -> None:
    run("INSERT INTO costs(episode_id, kind, detail, usd, ts) VALUES (?,?,?,?,?)",
        episode_id, kind, detail, usd, time.time())
    if episode_id:
        run("UPDATE episodes SET cost = cost + ? WHERE id=?", usd, episode_id)


def month_spend() -> float:
    start = time.mktime(time.localtime()[:2] + (1, 0, 0, 0, 0, 0, -1))
    r = one("SELECT COALESCE(SUM(usd),0) AS s FROM costs WHERE ts >= ?", start)
    return float(r["s"]) if r else 0.0


def get_episode(eid: int) -> dict | None:
    e = one("SELECT * FROM episodes WHERE id=?", eid)
    if e:
        e["meta"] = json.loads(e.get("meta") or "{}")
    return e


def update_episode(eid: int, **fields) -> None:
    if "meta" in fields and not isinstance(fields["meta"], str):
        fields["meta"] = json.dumps(fields["meta"])
    fields["updated"] = time.time()
    cols = ", ".join(f"{k}=?" for k in fields)
    run(f"UPDATE episodes SET {cols} WHERE id=?", *fields.values(), eid)


def merge_meta(eid: int, **items) -> dict:
    e = get_episode(eid)
    meta = e["meta"] if e else {}
    meta.update(items)
    update_episode(eid, meta=meta)
    return meta


def ensure_series(slug: str, name: str) -> int:
    r = one("SELECT id FROM series WHERE slug=?", slug)
    if r:
        return r["id"]
    return run("INSERT INTO series(slug, name, created) VALUES (?,?,?)", slug, name, time.time())


def next_episode_number(series_id: int) -> int:
    r = one("SELECT COALESCE(MAX(number),0) AS n FROM episodes WHERE series_id=?", series_id)
    return int(r["n"]) + 1


@contextmanager
def transaction():
    c = conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        yield c
        c.execute("COMMIT")
    except Exception:
        c.execute("ROLLBACK")
        raise
