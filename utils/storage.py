"""
Простое хранилище на SQLite для подписок, треков конкурса и голосов.
Подходит для MVP на Streamlit Cloud (файловая БД в /tmp или persistent volume).
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import streamlit as st

DB_PATH = Path(st.secrets.get("DB_PATH", "/tmp/suno_studio_helper.db") if hasattr(st, "secrets") else "/tmp/suno_studio_helper.db")


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def get_db():
    conn = _connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT UNIQUE,
                display_name TEXT,
                is_premium INTEGER DEFAULT 0,
                subscription_ends_at TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_email TEXT,
                yookassa_payment_id TEXT UNIQUE,
                amount REAL,
                status TEXT,
                type TEXT DEFAULT 'subscription',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS weekly_tracks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_email TEXT,
                display_name TEXT,
                title TEXT,
                week_key TEXT,
                file_name TEXT,
                file_path TEXT,
                votes INTEGER DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS track_votes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                track_id INTEGER,
                voter_email TEXT,
                week_key TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(track_id, voter_email)
            );
            """
        )


def get_or_create_user(email: str, display_name: str | None = None) -> dict[str, Any]:
    init_db()
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        if row:
            return dict(row)
        conn.execute(
            "INSERT INTO users (email, display_name) VALUES (?, ?)",
            (email, display_name or email.split("@")[0]),
        )
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        return dict(row)


def is_premium(email: str) -> bool:
    user = get_or_create_user(email)
    if not user.get("is_premium"):
        return False
    ends = user.get("subscription_ends_at")
    if not ends:
        return True
    try:
        ends_dt = datetime.fromisoformat(ends)
        return ends_dt > datetime.now(timezone.utc)
    except Exception:
        return False


def activate_subscription(email: str, days: int = 30, payment_id: str | None = None) -> None:
    init_db()
    ends = datetime.now(timezone.utc) + timedelta(days=days)
    with get_db() as conn:
        conn.execute(
            """
            UPDATE users
            SET is_premium = 1, subscription_ends_at = ?
            WHERE email = ?
            """,
            (ends.isoformat(), email),
        )
        if payment_id:
            conn.execute(
                """
                INSERT OR IGNORE INTO payments (user_email, yookassa_payment_id, amount, status, type)
                VALUES (?, ?, 199.0, 'succeeded', 'subscription')
                """,
                (email, payment_id),
            )


def get_current_week_key() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%G-W%V")


def submit_track(
    email: str,
    display_name: str,
    title: str,
    file_name: str,
    file_path: str,
) -> int:
    init_db()
    week_key = get_current_week_key()
    with get_db() as conn:
        existing = conn.execute(
            "SELECT id FROM weekly_tracks WHERE user_email = ? AND week_key = ?",
            (email, week_key),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE weekly_tracks
                SET title = ?, file_name = ?, file_path = ?, display_name = ?
                WHERE id = ?
                """,
                (title, file_name, file_path, display_name, existing["id"]),
            )
            return existing["id"]
        cur = conn.execute(
            """
            INSERT INTO weekly_tracks (user_email, display_name, title, week_key, file_name, file_path)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (email, display_name, title, week_key, file_name, file_path),
        )
        return cur.lastrowid


def list_tracks(week_key: str | None = None) -> list[dict]:
    init_db()
    week_key = week_key or get_current_week_key()
    with get_db() as conn:
        rows = conn.execute(
            """
            SELECT * FROM weekly_tracks
            WHERE week_key = ?
            ORDER BY votes DESC, created_at ASC
            """,
            (week_key,),
        ).fetchall()
        return [dict(r) for r in rows]


def vote_for_track(track_id: int, voter_email: str) -> tuple[bool, str]:
    init_db()
    week_key = get_current_week_key()
    with get_db() as conn:
        track = conn.execute("SELECT * FROM weekly_tracks WHERE id = ?", (track_id,)).fetchone()
        if not track:
            return False, "Трек не найден"
        if track["user_email"] == voter_email:
            return False, "Нельзя голосовать за свой трек"
        if track["week_key"] != week_key:
            return False, "Голосование только за треки текущей недели"

        try:
            conn.execute(
                "INSERT INTO track_votes (track_id, voter_email, week_key) VALUES (?, ?, ?)",
                (track_id, voter_email, week_key),
            )
            conn.execute("UPDATE weekly_tracks SET votes = votes + 1 WHERE id = ?", (track_id,))
            return True, "Голос учтён"
        except sqlite3.IntegrityError:
            return False, "Вы уже голосовали за этот трек"
