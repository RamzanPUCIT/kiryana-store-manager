"""SQLite storage. Every module talks to the database through these helpers."""

import os
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

SCHEMA = Path(__file__).with_name("schema.sql")


def db_path() -> Path:
    return Path(os.environ.get("KIRYANA_DB", "data/kiryana.db"))


def shop_tz() -> ZoneInfo:
    return ZoneInfo(os.environ.get("TZ_NAME", "Asia/Karachi"))


def now_local() -> datetime:
    return datetime.now(shop_tz())


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA.read_text())


def rows(sql: str, params: tuple = ()) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def one(sql: str, params: tuple = ()) -> dict | None:
    with connect() as conn:
        r = conn.execute(sql, params).fetchone()
    return dict(r) if r else None


def log_job(job: str, status: str, detail: str = "") -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO job_log (job, status, detail, at) VALUES (?, ?, ?, ?)",
            (job, status, detail, now_local().isoformat(timespec="seconds")),
        )
