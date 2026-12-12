"""Upload pliku: strumieniowy zapis z limitem, biała lista formatów, sygnatury, nazwa.

Treść żądania multipart jest czytana kawałkami i od razu zapisywana do pliku tymczasowego
w katalogu danych. Limit ``max_upload_bytes`` jest sprawdzany w trakcie zapisu: po
przekroczeniu zapis się kończy, plik jest kasowany, a klient dostaje 413. Nazwa z klienta
służy tylko jako ``display_name``; na dysku plik to ``<job_id>/input.<ext>``.
Nic z tego modułu nie loguje nazwy ani treści pliku.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import IO, Any, cast

from fastapi import HTTPException, Request
from python_multipart.exceptions import MultipartParseError
from python_multipart.multipart import MultipartParser, parse_options_header

from .errors import api_error

ALLOWED_EXTENSIONS = frozenset({".mp4", ".mov", ".mp3"})
FILE_FIELD = "file"
CONFIG_FIELD = "config"
MAX_CONFIG_BYTES = 64 * 1024
MAX_PARTS = 8
MAX_HEADER_BYTES = 8 * 1024
MAX_DISPLAY_NAME = 120
BODY_OVERHEAD_BYTES = 1024 * 1024  # granice multipart i pole config
SIGNATURE_BYTES = 12

_FORMAT_PL = "Nieobsługiwany format pliku. Dozwolone formaty: MP4, MOV i MP3."
_TOO_LARGE_PL = "Plik jest większy niż dozwolony limit rozmiaru."


class _FileTooLarge(Exception):
    pass


def too_large() -> HTTPException:
    return api_error(413, "file_too_large", _TOO_LARGE_PL)


def sanitize_name(raw: str) -> tuple[str, str]:
    """Zwraca ``(display_name, rozszerzenie)``; rzuca 422, gdy format jest niedozwolony.

    Bierze tylko ostatni element ścieżki (oba separatory) i usuwa znaki sterujące.
    """
    name = PurePosixPath(raw.replace("\\", "/")).name
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    suffix = PurePosixPath(name).suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise api_error(422, "format_unsupported", _FORMAT_PL)
    if len(name) > MAX_DISPLAY_NAME:
        name = name[-MAX_DISPLAY_NAME:]
    return name, suffix


def check_signature(path: Path, ext: str) -> None:
    """MP4/MOV: ``ftyp`` na bajtach 4-8; MP3: ``ID3`` albo ramka MPEG (11 bitów synchronizacji)."""
    with path.open("rb") as handle:
        head = handle.read(SIGNATURE_BYTES)
    if ext in {".mp4", ".mov"}:
        ok = len(head) >= 8 and head[4:8] == b"ftyp"
    else:
        ok = head[:3] == b"ID3" or (len(head) >= 2 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0)
    if not ok:
        raise api_error(422, "format_unsupported", _FORMAT_PL)


@dataclass
class ParsedUpload:
    tmp_path: Path | None = None
    size: int = 0
    display_name: str = ""
    ext: str = ""
    config_raw: bytes | None = None
    seconds: float = 0.0

    def discard(self) -> None:
        if self.tmp_path is not None:
            self.tmp_path.unlink(missing_ok=True)
            self.tmp_path = None


@dataclass
class _Collector:
    tmp_dir: Path
    max_bytes: int
    result: ParsedUpload = field(default_factory=ParsedUpload)
    parts: int = 0
    _field_name: bytearray = field(default_factory=bytearray)
    _field_value: bytearray = field(default_factory=bytearray)
    _headers: dict[bytes, bytes] = field(default_factory=dict)
    _header_bytes: int = 0
    _target: str | None = None
    _handle: IO[bytes] | None = None
    _config: bytearray = field(default_factory=bytearray)

    # --- wywołania parsera ---------------------------------------------------------------
    def on_part_begin(self) -> None:
        self.parts += 1
        if self.parts > MAX_PARTS:
            raise api_error(422, "upload_invalid", "Żądanie ma zbyt wiele części.")
        self._headers = {}
        self._header_bytes = 0
        self._target = None

    def on_header_field(self, data: bytes, start: int, end: int) -> None:
        self._count(end - start)
        self._field_name += data[start:end]

    def on_header_value(self, data: bytes, start: int, end: int) -> None:
        self._count(end - start)
        self._field_value += data[start:end]

    def on_header_end(self) -> None:
        self._headers[bytes(self._field_name).lower()] = bytes(self._field_value)
        self._field_name = bytearray()
        self._field_value = bytearray()

    def on_headers_finished(self) -> None:
        disposition = self._headers.get(b"content-disposition", b"")
        _, params = parse_options_header(disposition)
        name = params.get(b"name", b"").decode("utf-8", "replace")
        if name == FILE_FIELD:
            if self.result.tmp_path is not None:
                raise api_error(422, "upload_invalid", "Wyślij dokładnie jeden plik.")
            raw_name = params.get(b"filename", b"").decode("utf-8", "replace")
            self.result.display_name, self.result.ext = sanitize_name(raw_name)  # przed zapisem
            self.tmp_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(dir=self.tmp_dir, prefix="upload-", suffix=".part")
            self._handle = os.fdopen(fd, "wb")
            self.result.tmp_path = Path(tmp_name)
            self._target = FILE_FIELD
        elif name == CONFIG_FIELD:
            self._target = CONFIG_FIELD
            self._config = bytearray()
        else:
            self._target = None

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        chunk = data[start:end]
        if self._target == FILE_FIELD and self._handle is not None:
            self.result.size += len(chunk)
            if self.result.size > self.max_bytes:
                raise _FileTooLarge
            self._handle.write(chunk)
        elif self._target == CONFIG_FIELD:
            self._config += chunk
            if len(self._config) > MAX_CONFIG_BYTES:
                raise api_error(422, "config_invalid", "Konfiguracja zadania jest zbyt duża.")

    def on_part_end(self) -> None:
        if self._target == FILE_FIELD:
            self.close()
        elif self._target == CONFIG_FIELD:
            self.result.config_raw = bytes(self._config)
        self._target = None

    # --- pomocnicze ----------------------------------------------------------------------
    def _count(self, n: int) -> None:
        self._header_bytes += n
        if self._header_bytes > MAX_HEADER_BYTES:
            raise api_error(422, "upload_invalid", "Nagłówki żądania są zbyt duże.")

    def close(self) -> None:
        if self._handle is not None:
            self._handle.close()
            self._handle = None

    def callbacks(self) -> dict[str, Any]:
        return {
            "on_part_begin": self.on_part_begin,
            "on_header_field": self.on_header_field,
            "on_header_value": self.on_header_value,
            "on_header_end": self.on_header_end,
            "on_headers_finished": self.on_headers_finished,
            "on_part_data": self.on_part_data,
            "on_part_end": self.on_part_end,
        }


async def receive_upload(request: Request, tmp_dir: Path, max_bytes: int) -> ParsedUpload:
    """Czyta ``multipart/form-data`` strumieniowo; plik trafia do ``tmp_dir``.

    Błędy: 413 ``file_too_large``, 422 ``format_unsupported``/``upload_invalid``/``file_missing``.
    Po błędzie plik tymczasowy jest usunięty.
    """
    content_type = request.headers.get("content-type", "")
    main_type, params = parse_options_header(content_type.encode("latin-1", "replace"))
    boundary = params.get(b"boundary")
    if main_type.lower() != b"multipart/form-data" or not boundary:
        raise api_error(
            422,
            "upload_invalid",
            "Wyślij plik jako multipart/form-data (pola: file i config).",
        )
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > max_bytes + BODY_OVERHEAD_BYTES:
        raise too_large()

    started = time.perf_counter()
    collector = _Collector(tmp_dir=tmp_dir, max_bytes=max_bytes)
    parser = MultipartParser(boundary, cast("Any", collector.callbacks()))
    try:
        async for chunk in request.stream():
            await asyncio.to_thread(parser.write, chunk)
        await asyncio.to_thread(parser.finalize)
    except _FileTooLarge:
        collector.close()
        collector.result.discard()
        raise too_large() from None
    except MultipartParseError:
        collector.close()
        collector.result.discard()
        raise api_error(422, "upload_invalid", "Żądanie multipart jest uszkodzone.") from None
    except BaseException:
        collector.close()
        collector.result.discard()
        raise
    collector.close()
    result = collector.result
    result.seconds = time.perf_counter() - started
    if result.tmp_path is None or result.size == 0:
        result.discard()
        raise api_error(
            422, "file_missing", "Nie przesłano pliku (pole file) albo plik jest pusty."
        )
    return result
