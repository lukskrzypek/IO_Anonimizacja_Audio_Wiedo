"""Zaszyfrowany magazyn mapowań (job_id + det_id -> blob) i kontrolowane odzyskiwanie."""

from __future__ import annotations

import re

from . import config
from .audit import audit
from .crypto import decrypt_blob, encrypt_blob
from .db import connect
from .errors import AuthorizationError, DecryptionError, NotFoundError
from .users import Session, get_session

_ID = re.compile(r"^[A-Za-z0-9_.:\-]{1,128}$")


def _check_ids(job_id: str, det_id: str) -> None:
    if not _ID.match(job_id) or not _ID.match(det_id):
        raise ValueError("job_id i det_id: 1-128 znaków [A-Za-z0-9_.:-].")


def _aad(job_id: str, det_id: str) -> bytes:
    return f"{job_id}\x00{det_id}".encode()


def save_mapping(job_id: str, det_id: str, blob: bytes) -> None:
    """Zapisuje blob zaszyfrowany kluczem magazynu (AAD = job_id+det_id, więc nie da się go
    podmienić między wpisami). Ponowny zapis tej samej pary nadpisuje wpis."""
    _check_ids(job_id, det_id)
    enc = encrypt_blob(blob, config.subkey("store"), _aad(job_id, det_id))
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO mappings (job_id, det_id, blob) VALUES (?,?,?)",
            (job_id, det_id, enc),
        )


def load_mapping(job_id: str, det_id: str) -> bytes:
    """Odczyt na potrzeby pipeline'u. Odzyskiwanie oryginałów przez człowieka
    MUSI iść przez `recover_original` (rola + audyt)."""
    _check_ids(job_id, det_id)
    with connect() as conn:
        row = conn.execute(
            "SELECT blob FROM mappings WHERE job_id=? AND det_id=?", (job_id, det_id)
        ).fetchone()
    if row is None:
        raise NotFoundError("Brak mapowania.")
    return decrypt_blob(row[0], config.subkey("store"), _aad(job_id, det_id))


def recover_original(session: Session, job_id: str, det_id: str) -> bytes:
    """Odzyskanie oryginału: tylko rola `authorized`, każda próba trafia do logu."""
    current = get_session(getattr(session, "token", ""))  # rola z bazy; AuthorizationError
    if current.role != "authorized":
        audit("recover_denied", current.login, job_id, {"det_id": det_id, "reason": "role"})
        raise AuthorizationError("Brak uprawnień do odzyskiwania oryginałów.", code="role_denied")
    try:
        data = load_mapping(job_id, det_id)
    except (NotFoundError, DecryptionError) as exc:
        err = type(exc).__name__
        audit("recover_failed", current.login, job_id, {"det_id": det_id, "error": err})
        raise
    audit("recover", current.login, job_id, {"det_id": det_id})  # przed zwróceniem danych
    return data
