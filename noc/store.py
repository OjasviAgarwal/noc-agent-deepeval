"""SQLite store: latest state tables + history tables.

The simulator is the only writer. The agent's tools and the eval oracle are readers.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS devices (
    name     TEXT PRIMARY KEY,
    role     TEXT NOT NULL,
    model    TEXT NOT NULL,
    mgmt_ip  TEXT NOT NULL,
    asn      INTEGER,
    cpu_pct  REAL NOT NULL,
    mem_pct  REAL NOT NULL,
    temp_c   REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS interfaces (
    device         TEXT NOT NULL,
    name           TEXT NOT NULL,
    peer_device    TEXT NOT NULL,
    peer_interface TEXT NOT NULL,
    speed_gbps     INTEGER NOT NULL,
    kind           TEXT NOT NULL,          -- fabric | access
    oper_status    TEXT NOT NULL,          -- up | down
    util_pct       REAL NOT NULL,
    in_errors      INTEGER NOT NULL,
    crc_errors     INTEGER NOT NULL,
    PRIMARY KEY (device, name)
);

CREATE TABLE IF NOT EXISTS links (
    id          TEXT PRIMARY KEY,
    a_device    TEXT NOT NULL,
    a_interface TEXT NOT NULL,
    b_device    TEXT NOT NULL,
    b_interface TEXT NOT NULL,
    speed_gbps  INTEGER NOT NULL,
    kind        TEXT NOT NULL,
    status      TEXT NOT NULL,             -- up | down
    util_pct    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS bgp_sessions (
    device            TEXT NOT NULL,
    neighbor          TEXT NOT NULL,
    remote_as         INTEGER NOT NULL,
    state             TEXT NOT NULL,       -- Established | Idle | Active | Connect
    prefixes_received INTEGER NOT NULL,
    PRIMARY KEY (device, neighbor)
);

CREATE TABLE IF NOT EXISTS alerts (
    key         TEXT PRIMARY KEY,          -- stable identity of the condition
    severity    TEXT NOT NULL,             -- warning | critical
    kind        TEXT NOT NULL,
    device      TEXT NOT NULL,
    message     TEXT NOT NULL,
    first_tick  INTEGER NOT NULL,
    last_tick   INTEGER NOT NULL,
    active      INTEGER NOT NULL           -- 1 | 0
);

CREATE TABLE IF NOT EXISTS device_history (
    tick    INTEGER NOT NULL,
    device  TEXT NOT NULL,
    cpu_pct REAL NOT NULL,
    mem_pct REAL NOT NULL,
    temp_c  REAL NOT NULL,
    PRIMARY KEY (tick, device)
);

CREATE TABLE IF NOT EXISTS interface_history (
    tick        INTEGER NOT NULL,
    device      TEXT NOT NULL,
    name        TEXT NOT NULL,
    oper_status TEXT NOT NULL,
    util_pct    REAL NOT NULL,
    crc_errors  INTEGER NOT NULL,
    PRIMARY KEY (tick, device, name)
);
"""


def connect(db_path: str | Path, *, readonly: bool = False) -> sqlite3.Connection:
    if readonly:
        conn = sqlite3.connect(f"file:{Path(db_path).resolve()}?mode=ro", uri=True, timeout=5)
    else:
        conn = sqlite3.connect(str(db_path), timeout=5)
        conn.execute("PRAGMA journal_mode=WAL")
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: object) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )


def copy_db(src: sqlite3.Connection, dest_path: str | Path) -> None:
    """Point-in-time copy of the whole database (used for the 'stale' agent bug)."""
    dest = sqlite3.connect(str(dest_path))
    try:
        src.backup(dest)
        dest.execute("PRAGMA journal_mode=DELETE")  # plain file, so read-only opens work
    finally:
        dest.close()
