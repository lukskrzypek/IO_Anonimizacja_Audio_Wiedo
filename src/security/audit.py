"""Log audytowy: tylko dopisywanie (triggery SQLite), łańcuch HMAC i osobna kotwica.

Każdy wpis ma `hash = HMAC(klucz_audytu, poprzedni_hash | pola wpisu)`; klucz audytu to podklucz
HKDF z klucza głównego, więc bez hasła głównego nie da się przeliczyć łańcucha po edycji.
Po każdym wpisie zapisywana jest też kotwica (`audit.anchor`: liczba wpisów i ostatni skrót,
z własnym MAC) w osobnym pliku, więc obcięcie końca logu (np. po zdjęciu triggerów)
wykrywa `verify_audit_chain`.

Granica: kotwica leży na tym samym dysku. Kto zna hasło główne, może przebudować zarówno log,
jak i kotwicę. Kopia kotwicy poza maszyną jest poza zakresem modułu.

Bez danych osobowych: login zapisywany jako pseudonim (HMAC z kluczem modułu), a szczegóły
są filtrowane (dozwolone tylko proste, krótkie wartości o bezpiecznym alfabecie).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
from typing import Any

from . import config
from .db import connect

GENESIS = "0" * 64
ANCHOR_FILE = "audit.anchor"
JOB_ID = re.compile(r"^job_[0-9a-f]{12}$")  # CONTRACTS v0.3 pkt d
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


def _eq(a: object, b: object) -> bool:
    """Porównanie stałoczasowe na bytes (działa dla dowolnych znaków, bez TypeError)."""
    return hmac.compare_digest(
        str(a).encode("utf-8", "surrogatepass"), str(b).encode("utf-8", "surrogatepass")
    )


def _hash(prev: str, ts: float, event: str, uref: str, job_id: str | None, details: str) -> str:
    payload = json.dumps([prev, ts, event, uref, job_id, details], separators=(",", ":"))
    return hmac.new(config.subkey("audit-chain"), payload.encode(), hashlib.sha256).hexdigest()


def _anchor_mac(count: int, last_hash: str) -> str:
    msg = f"{count}\x00{last_hash}".encode()
    return hmac.new(config.subkey("audit-anchor"), msg, hashlib.sha256).hexdigest()


def _write_anchor(count: int, last_hash: str) -> None:
    doc = {"count": count, "last_hash": last_hash, "mac": _anchor_mac(count, last_hash)}
    config.atomic_write_bytes(config.data_dir() / ANCHOR_FILE, json.dumps(doc).encode())


def check_job_id(job_id: str | None) -> None:
    if job_id is not None and not (isinstance(job_id, str) and JOB_ID.match(job_id)):
        raise ValueError("job_id w logu audytowym: 'job_' + 12 znaków hex albo None.")


def append(
    conn: sqlite3.Connection, event: str, user: str, job_id: str | None, details: dict[str, Any]
) -> None:
    """Dopisuje wpis w ISTNIEJĄCEJ transakcji `conn` (wywołujący robi BEGIN IMMEDIATE i COMMIT).

    Dzięki temu zmiana stanu (np. licznik błędnych logowań) i jej wpis audytowy są atomowe.
    Kotwica jest zapisywana pod blokadą zapisu bazy, więc kolejność kotwic jest zgodna z wpisami.
    """
    check_job_id(job_id)
    uref = user_ref(user)
    det = json.dumps(_sanitize(details), sort_keys=True, separators=(",", ":"))
    ts = config.now()
    row = conn.execute("SELECT hash FROM audit ORDER BY id DESC LIMIT 1").fetchone()
    prev = row[0] if row else GENESIS
    h = _hash(prev, ts, event, uref, job_id, det)
    conn.execute(
        "INSERT INTO audit (ts, event, user_ref, job_id, details, prev_hash, hash)"
        " VALUES (?,?,?,?,?,?,?)",
        (ts, event, uref, job_id, det, prev, h),
    )
    count = conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
    _write_anchor(count, h)


def audit(event: str, user: str, job_id: str | None, details: dict) -> None:
    """Dopisuje wpis. Błąd zapisu propaguje się do wywołującego (brak cichej utraty wpisu)."""
    check_job_id(job_id)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            append(conn, event, user, job_id, details)
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


def read_audit() -> list[dict[str, Any]]:
    """Zwraca wpisy logu (do przeglądu/testów)."""
    with connect() as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM audit ORDER BY id")]


def _anchor_ok(rows: list[dict[str, Any]]) -> bool:
    path = config.data_dir() / ANCHOR_FILE
    if not path.exists():
        return not rows  # pusty log bez kotwicy jest poprawny; niepusty bez kotwicy nie
    try:
        doc = json.loads(path.read_bytes())
        count, last_hash, mac = doc["count"], doc["last_hash"], doc["mac"]
        if not (isinstance(count, int) and isinstance(last_hash, str) and isinstance(mac, str)):
            return False
    except (ValueError, KeyError, TypeError):
        return False
    if count < 1 or not _eq(mac, _anchor_mac(count, last_hash)):
        return False
    # Log może być dłuższy od kotwicy (awaria między zapisem a commitem), nigdy krótszy.
    return len(rows) >= count and _eq(rows[count - 1]["hash"], last_hash)


def verify_audit_chain() -> bool:
    """False = log był modyfikowany lub obcięty poza API (łańcuch HMAC + kotwica)."""
    prev = GENESIS
    rows = read_audit()
    for r in rows:
        expected = _hash(prev, r["ts"], r["event"], r["user_ref"], r["job_id"], r["details"])
        if not _eq(r["prev_hash"], prev) or not _eq(r["hash"], expected):
            return False
        prev = r["hash"]
    return _anchor_ok(rows)
