"""Log audytowy: tylko dopisywanie (triggery SQLite) + łańcuch skrótów (wykrywanie edycji).

Bez danych osobowych: login zapisywany jako pseudonim (HMAC z kluczem modułu), a szczegóły
są filtrowane (dozwolone tylko proste, krótkie wartości o bezpiecznym alfabecie).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import Any

from . import config
from .db import connect

GENESIS = "0" * 64
_SAFE_STR = re.compile(r"^[A-Za-z0-9_.:\-]{1,64}$")
_FORBIDDEN_KEY_PARTS = (
    "pass", "secret", "key", "totp", "blob", "original", "content", "data", "text",
    "name", "email", "plate", "face", "voice", "login",
)  # fmt: skip


def user_ref(user: str) -> str:
    """Pseudonim użytkownika w logu (nieodwracalny bez klucza modułu)."""
    if user == "system":
        return user
    mac = hmac.new(config.subkey("audit-user"), user.encode(), hashlib.sha256)
    return mac.hexdigest()[:16]


def _sanitize(details: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    dropped = 0
    for k, v in details.items():
        if any(p in str(k).lower() for p in _FORBIDDEN_KEY_PARTS):
            dropped += 1
        elif v is None or isinstance(v, bool | int | float):
            clean[str(k)] = v
        elif isinstance(v, str):
            clean[str(k)] = v if _SAFE_STR.match(v) else "<redacted>"
        else:
            dropped += 1
    if dropped:
        clean["_dropped_fields"] = dropped
    return clean


def _hash(prev: str, ts: float, event: str, uref: str, job_id: str | None, details: str) -> str:
    payload = json.dumps([prev, ts, event, uref, job_id, details], separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def audit(event: str, user: str, job_id: str | None, details: dict) -> None:
    """Dopisuje wpis. Błąd zapisu propaguje się do wywołującego (brak cichej utraty wpisu)."""
    uref = user_ref(user)
    det = json.dumps(_sanitize(details), sort_keys=True, separators=(",", ":"))
    ts = config.now()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
            prev = row[0] if row else GENESIS
            h = _hash(prev, ts, event, uref, job_id, det)
            conn.execute(
                "INSERT INTO audit (ts, event, user_ref, job_id, details, prev_hash, hash)"
                " VALUES (?,?,?,?,?,?,?)",
                (ts, event, uref, job_id, det, prev, h),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def read_audit() -> list[dict[str, Any]]:
    """Zwraca wpisy logu (do przeglądu/testów)."""
    with connect() as conn:
        conn.row_factory = __import__("sqlite3").Row
        return [dict(r) for r in conn.execute("SELECT * FROM audit ORDER BY id")]


def verify_audit_chain() -> bool:
    """Sprawdza ciągłość łańcucha skrótów; False = log był modyfikowany poza API."""
    prev = GENESIS
    for r in read_audit():
        expected = _hash(prev, r["ts"], r["event"], r["user_ref"], r["job_id"], r["details"])
        if r["prev_hash"] != prev or r["hash"] != expected:
            return False
        prev = r["hash"]
    return True
