"""SQLite-tietokanta yhdessä paikassa (/data/taikapeili.db).

Kaikki kutsut ovat lyhyitä ja synkronisia; async-koodi kutsuu niitä
asyncio.to_thread()-kautta, jottei tapahtumasilmukka jumitu.
WAL-tila sallii samanaikaisen lukemisen ja kirjoittamisen.
"""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import Iterable

from app.config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS price (
    start_utc TEXT PRIMARY KEY,      -- ISO 8601 UTC, esim. 2026-12-06T22:45:00+00:00
    end_utc   TEXT NOT NULL,
    spot      REAL NOT NULL          -- pörssihinta snt/kWh sis. ALV
);
CREATE TABLE IF NOT EXISTS consumption (
    ts_utc TEXT PRIMARY KEY,
    watts  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS heating_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc TEXT NOT NULL,
    heating_on INTEGER NOT NULL,
    mode TEXT NOT NULL,
    reason TEXT,
    success INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(settings.db_path, timeout=5)
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def init() -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    with closing(connect()) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        conn.commit()


def utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


# --- hinnat -----------------------------------------------------------------

def upsert_prices(rows: Iterable[tuple[str, str, float]]) -> int:
    rows = list(rows)
    with closing(connect()) as conn, conn:
        conn.executemany(
            "INSERT INTO price (start_utc, end_utc, spot) VALUES (?, ?, ?) "
            "ON CONFLICT(start_utc) DO UPDATE SET end_utc = excluded.end_utc, spot = excluded.spot",
            rows,
        )
    return len(rows)


def prices_between(start: datetime, end: datetime) -> list[tuple[str, str, float]]:
    with closing(connect()) as conn:
        return conn.execute(
            "SELECT start_utc, end_utc, spot FROM price WHERE start_utc >= ? AND start_utc < ? ORDER BY start_utc",
            (utc_iso(start), utc_iso(end)),
        ).fetchall()


def prune(before: datetime) -> None:
    """Poista vanha data, ettei SD-kortti täyty (oletus: 60 vrk)."""
    with closing(connect()) as conn, conn:
        conn.execute("DELETE FROM price WHERE start_utc < ?", (utc_iso(before),))
        conn.execute("DELETE FROM consumption WHERE ts_utc < ?", (utc_iso(before),))
        conn.execute("DELETE FROM heating_log WHERE ts_utc < ?", (utc_iso(before),))


# --- kulutus ----------------------------------------------------------------

def insert_consumption(ts: datetime, watts: float) -> None:
    with closing(connect()) as conn, conn:
        conn.execute("INSERT OR REPLACE INTO consumption (ts_utc, watts) VALUES (?, ?)", (utc_iso(ts), watts))


def consumption_since(since: datetime) -> list[tuple[str, float]]:
    with closing(connect()) as conn:
        return conn.execute(
            "SELECT ts_utc, watts FROM consumption WHERE ts_utc >= ? ORDER BY ts_utc", (utc_iso(since),)
        ).fetchall()


# --- lämmitys ja avain-arvo -------------------------------------------------

def log_heating(heating_on: bool, mode: str, reason: str, success: bool) -> None:
    with closing(connect()) as conn, conn:
        conn.execute(
            "INSERT INTO heating_log (ts_utc, heating_on, mode, reason, success) VALUES (?, ?, ?, ?, ?)",
            (utc_iso(datetime.now(timezone.utc)), int(heating_on), mode, reason, int(success)),
        )


def get_kv(key: str, default: str | None = None) -> str | None:
    with closing(connect()) as conn:
        row = conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_kv(key: str, value: str) -> None:
    with closing(connect()) as conn, conn:
        conn.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?, ?)", (key, value))
