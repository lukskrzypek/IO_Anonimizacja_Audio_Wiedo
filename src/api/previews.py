"""Podgląd bez nagłówka Authorization (CONTRACTS v0.4 pkt b): krótkotrwałe tokeny i Range.

Token ``<losowy>.<HMAC>`` jest powiązany z ``job_id`` i sesją, ważny 5 minut i unieważniany
wylogowaniem. Klucz HMAC jest losowy na proces i nigdzie nie jest zapisywany. Tokenu nie wolno
logować (``middleware.PreviewPathMaskFilter`` maskuje ścieżkę ``/preview/*`` w logu dostępowym).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from fastapi.responses import StreamingResponse

import security

from .errors import api_error

PREVIEW_TTL_SECONDS = 300
CHUNK_BYTES = 256 * 1024
PURGE_AFTER_SECONDS = 3600
# Atrapa: gdy zadanie nie ma pliku wyniku ani wejścia, podglądem jest próbka z repo.
SAMPLES_DIR = Path(__file__).resolve().parents[2] / "data" / "samples"
SAMPLE_PREVIEW = "sample_720p.mp4"

_MEDIA_TYPES = {".mp4": "video/mp4", ".mov": "video/mp4", ".mp3": "audio/mpeg"}


@dataclass
class _Entry:
    job_id: str
    session_token: str
    expires: float
    revoked: bool = False


def _forbidden() -> Exception:
    return api_error(403, "preview_token_invalid", "Nieprawidłowy link do podglądu.")


def _expired() -> Exception:
    return api_error(410, "preview_token_expired", "Link do podglądu wygasł. Poproś o nowy link.")


class PreviewTokens:
    def __init__(self) -> None:
        self._key = secrets.token_bytes(32)
        self._lock = threading.Lock()
        self._entries: dict[str, _Entry] = {}

    def _sign(self, ident: str, entry: _Entry) -> str:
        session_hash = hashlib.sha256(entry.session_token.encode()).hexdigest()
        msg = f"{ident}|{entry.job_id}|{session_hash}|{entry.expires!r}".encode()
        return hmac.new(self._key, msg, hashlib.sha256).hexdigest()[:32]

    def issue(self, job_id: str, session_token: str, now: float) -> str:
        entry = _Entry(job_id, session_token, now + PREVIEW_TTL_SECONDS)
        ident = secrets.token_urlsafe(16)
        with self._lock:
            self._entries = {
                k: v for k, v in self._entries.items() if v.expires + PURGE_AFTER_SECONDS > now
            }
            self._entries[ident] = entry
        return f"{ident}.{self._sign(ident, entry)}"

    def resolve(self, token: str, now: float) -> str:
        """Zwraca ``job_id``; 403 dla nieznanego/podrobionego, 410 dla wygasłego/unieważnionego."""
        ident, _, sig = token.partition(".")
        with self._lock:
            entry = self._entries.get(ident)
            if entry is None or not hmac.compare_digest(sig, self._sign(ident, entry)):
                raise _forbidden()
            revoked, expires, session_token, job_id = (
                entry.revoked,
                entry.expires,
                entry.session_token,
                entry.job_id,
            )
        if revoked or now >= expires:
            raise _expired()
        try:
            security.get_session(session_token)  # sesja nadal żyje (np. nie wygasła)
        except security.AuthorizationError:
            raise _expired() from None
        return job_id

    def revoke_session(self, session_token: str) -> None:
        with self._lock:
            for entry in self._entries.values():
                if entry.session_token == session_token:
                    entry.revoked = True

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()


PREVIEWS = PreviewTokens()


def pick_preview_file(candidates: list[Path]) -> Path:
    """Wynik pipeline, potem wejście zadania, na końcu próbka z ``data/samples``."""
    for path in [*candidates, SAMPLES_DIR / SAMPLE_PREVIEW]:
        if path.is_file() and path.suffix.lower() in _MEDIA_TYPES:
            return path
    raise api_error(404, "preview_file_missing", "Brak pliku podglądu dla tego zadania.")


def _parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """Pojedynczy zakres → (start, end) włącznie; None = brak/niepoprawny (serwuj całość).

    Zakres poza plikiem to 416.
    """
    if not header:
        return None
    unit, _, spec = header.partition("=")
    if unit.strip().lower() != "bytes" or "," in spec:
        return None
    first, dash, last = spec.strip().partition("-")
    if not dash:
        return None
    try:
        if first == "":  # sufiks: ostatnie N bajtów
            length = int(last)
            if length <= 0:
                raise ValueError
            start, end = max(0, size - length), size - 1
        else:
            start = int(first)
            end = int(last) if last else size - 1
    except ValueError:
        return None
    if start < 0 or start >= size or end < start:
        raise api_error(
            416,
            "range_not_satisfiable",
            "Żądany zakres bajtów jest poza plikiem.",
            {"Content-Range": f"bytes */{size}"},
        )
    return start, min(end, size - 1)


def _iter_file(path: Path, start: int, end: int) -> Iterator[bytes]:
    remaining = end - start + 1
    with path.open("rb") as fh:
        fh.seek(start)
        while remaining > 0:
            chunk = fh.read(min(CHUNK_BYTES, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def file_response(path: Path, range_header: str | None) -> StreamingResponse:
    size = path.stat().st_size
    media_type = _MEDIA_TYPES[path.suffix.lower()]
    rng = _parse_range(range_header, size)
    headers = {"Accept-Ranges": "bytes"}
    if rng is None:
        start, end, status = 0, size - 1, 200
    else:
        start, end, status = rng[0], rng[1], 206
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers["Content-Length"] = str(max(0, end - start + 1))
    return StreamingResponse(
        _iter_file(path, start, end), status_code=status, media_type=media_type, headers=headers
    )
