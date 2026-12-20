"""Połączenie SQLite i schemat. Pliki z uprawnieniami 0600."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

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
    last_totp_step INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
    lock_level INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY, login TEXT NOT NULL, issued REAL NOT NULL,
    expires REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0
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


def _migrate(conn: sqlite3.Connection) -> None:
    """Dodaje kolumny, których nie było w starszych bazach (`CREATE IF NOT EXISTS` ich nie doda)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    if "lock_level" not in cols:
        try:
            conn.execute("ALTER TABLE users ADD COLUMN lock_level INTEGER NOT NULL DEFAULT 0")
        except sqlite3.OperationalError:  # równoległe połączenie zdążyło pierwsze
            pass


def open_db(path: Path) -> sqlite3.Connection:
    """Otwiera bazę pod podaną ścieżką (tryb ręczny: BEGIN jawnie), tworzy schemat.

    Nowy plik dostaje uprawnienia 0600. Wołający zamyka połączenie."""
    new = not path.exists()
    conn = sqlite3.connect(path, timeout=10, isolation_level=None)
    try:
        if new:
            try:
                path.chmod(0o600)
            except OSError:
                pass
        conn.executescript(_SCHEMA)
        _migrate(conn)
    except BaseException:
        conn.close()
        raise
    return conn


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Połączenie z bazą modułu pod blokadą `config.guard` (rotacja klucza czeka na koniec).

    Klucze (`config.subkey`) trzeba pobierać WEWNĄTRZ tego bloku: poza nim rotacja mogłaby
    zmienić klucz między pobraniem a zapisem."""
    with config.guard:
        conn = open_db(config.data_dir() / "security.db")
        try:
            yield conn
        finally:
            conn.close()
