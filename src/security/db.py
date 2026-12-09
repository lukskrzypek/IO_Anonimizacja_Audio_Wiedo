"""Połączenie SQLite i schemat. Pliki z uprawnieniami 0600."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from . import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS mappings (
    job_id TEXT NOT NULL, det_id TEXT NOT NULL, blob BLOB NOT NULL,
    PRIMARY KEY (job_id, det_id)
);
CREATE TABLE IF NOT EXISTS users (
    login TEXT PRIMARY KEY, pw_hash TEXT NOT NULL, totp_secret BLOB NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('editor', 'authorized')),
    failed INTEGER NOT NULL DEFAULT 0, locked_until REAL NOT NULL DEFAULT 0,
    last_totp_step INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, event TEXT NOT NULL,
    user_ref TEXT NOT NULL, job_id TEXT, details TEXT NOT NULL,
    prev_hash TEXT NOT NULL, hash TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit
BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    path = config.data_dir() / "security.db"
    new = not path.exists()
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)  # tryb ręczny: BEGIN jawnie
    try:
        if new:
            try:
                path.chmod(0o600)
            except OSError:
                pass
        conn.executescript(_SCHEMA)
        yield conn
    finally:
        conn.close()
