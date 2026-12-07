"""Penyimpanan SQLite: jadwal postingan, log komentar, dan setting (mis. token yang diperbarui)."""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from .config import settings

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    image_url TEXT,
    platforms TEXT NOT NULL,          -- JSON list
    scheduled_at TEXT NOT NULL,       -- ISO UTC
    status TEXT NOT NULL DEFAULT 'scheduled',  -- scheduled|publishing|published|partial|failed|cancelled
    results TEXT,                     -- JSON {platform: {ok, id|error}}
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS comments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    platform TEXT NOT NULL,
    comment_id TEXT NOT NULL,
    post_id TEXT,
    author TEXT,
    text TEXT,
    reply TEXT,
    source TEXT,      -- rule|ai|manual
    action TEXT,      -- reply|skip|escalate
    status TEXT NOT NULL,  -- replied|dry_run|skipped|escalated|failed|pending
    note TEXT,
    created_at TEXT NOT NULL,
    UNIQUE(platform, comment_id)
);
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        conn = sqlite3.connect(settings.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init_db() -> None:
    with connect() as c:
        c.executescript(SCHEMA)
        # Post yang tertinggal di status 'publishing' berarti aplikasi berhenti saat sedang memposting
        # (mis. restart karena deploy). Jangan diposting ulang otomatis agar tidak dobel; minta dicek manual.
        c.execute(
            "UPDATE posts SET status='failed', results=? WHERE status='publishing'",
            (json.dumps({"_": {"ok": False, "error": "aplikasi restart saat memposting - cek manual apakah sudah terbit"}}),),
        )


# ---------- kv ----------
def kv_get(key: str) -> str | None:
    with connect() as c:
        row = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return row["value"] if row else None


def kv_set(key: str, value: str) -> None:
    with connect() as c:
        c.execute("INSERT INTO kv(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


# ---------- posts ----------
def add_post(text: str, image_url: str | None, platforms: list[str], scheduled_at: datetime) -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO posts(text,image_url,platforms,scheduled_at,created_at) VALUES(?,?,?,?,?)",
            (text, image_url or None, json.dumps(platforms), iso(scheduled_at), iso(now_utc())),
        )
        return cur.lastrowid


def claim_due_posts() -> list[sqlite3.Row]:
    """Ambil postingan yang jatuh tempo dan tandai 'publishing' agar tidak diproses dua kali."""
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM posts WHERE status='scheduled' AND scheduled_at<=? ORDER BY scheduled_at",
            (iso(now_utc()),),
        ).fetchall()
        for r in rows:
            c.execute("UPDATE posts SET status='publishing' WHERE id=?", (r["id"],))
        return rows


def finish_post(post_id: int, status: str, results: dict) -> None:
    with connect() as c:
        c.execute("UPDATE posts SET status=?, results=? WHERE id=?", (status, json.dumps(results), post_id))


def cancel_post(post_id: int) -> None:
    with connect() as c:
        c.execute("UPDATE posts SET status='cancelled' WHERE id=? AND status='scheduled'", (post_id,))


def list_posts(limit: int = 50) -> list[sqlite3.Row]:
    with connect() as c:
        return c.execute("SELECT * FROM posts ORDER BY scheduled_at DESC LIMIT ?", (limit,)).fetchall()


# ---------- comments ----------
def comment_seen(platform: str, comment_id: str) -> bool:
    with connect() as c:
        return c.execute(
            "SELECT 1 FROM comments WHERE platform=? AND comment_id=?", (platform, comment_id)
        ).fetchone() is not None


def reserve_comment(platform: str, comment_id: str, post_id: str | None, author: str, text: str) -> bool:
    """Catat komentar sebagai 'pending'. Return False jika sudah pernah diproses (dedupe)."""
    with connect() as c:
        try:
            c.execute(
                "INSERT INTO comments(platform,comment_id,post_id,author,text,status,created_at) VALUES(?,?,?,?,?,'pending',?)",
                (platform, comment_id, post_id, author, text, iso(now_utc())),
            )
            return True
        except sqlite3.IntegrityError:
            return False


def update_comment(platform: str, comment_id: str, **fields) -> None:
    cols = ", ".join(f"{k}=?" for k in fields)
    with connect() as c:
        c.execute(f"UPDATE comments SET {cols} WHERE platform=? AND comment_id=?", (*fields.values(), platform, comment_id))


def get_comment(row_id: int) -> sqlite3.Row | None:
    with connect() as c:
        return c.execute("SELECT * FROM comments WHERE id=?", (row_id,)).fetchone()


def list_comments(limit: int = 100, status: str | None = None) -> list[sqlite3.Row]:
    with connect() as c:
        if status:
            return c.execute("SELECT * FROM comments WHERE status=? ORDER BY id DESC LIMIT ?", (status, limit)).fetchall()
        return c.execute("SELECT * FROM comments ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def replies_last_hour(platform: str) -> int:
    since = iso(now_utc() - timedelta(hours=1))
    with connect() as c:
        return c.execute(
            "SELECT COUNT(*) FROM comments WHERE platform=? AND status IN ('replied','dry_run') AND created_at>=?",
            (platform, since),
        ).fetchone()[0]
