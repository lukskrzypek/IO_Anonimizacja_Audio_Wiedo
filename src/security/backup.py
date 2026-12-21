"""Kopia zapasowa magazynu: eksport do jednego zaszyfrowanego pliku i import do pustego katalogu.

Format pliku kopii (wersja 1, opis także w README.md):

    nagłówek (30 B): magia `ANONSBAK` (8) | wersja u16 | sól scrypt (16) | rozmiar bloku u32
    bloki:           długość u32 | nonce (12) | szyfrogram + tag GCM (16)   ... aż do końca pliku

Klucz kopii = scrypt(hasło kopii w NFC, sól z nagłówka). Hasło kopii jest niezależne od hasła
głównego. Każdy blok ma jawnie 4 MiB danych (ostatni 1-4 MiB), własny losowy nonce, a AAD =
nagłówek | numer bloku u64 | znacznik „ostatni blok” u8. Dzięki temu zamiana kolejności, usunięcie
końca, dopisanie bajtów i zmiana nagłówka kończą się błędem GCM albo błędem struktury.
Znacznik „ostatni” nie leży w pliku: czytelnik wnioskuje go z tego, czy po bloku jest jeszcze coś.

Po odszyfrowaniu bloki tworzą jeden strumień wpisów: `nazwa_len u16 | nazwa | rozmiar u64 | dane`,
zakończony `nazwa_len = 0`. Dozwolone są wyłącznie cztery nazwy plików magazynu
(`security.db`, `audit.anchor`, `master.salt`, `master.check`), więc `..`, ścieżki bezwzględne,
separatory i linki nie mają jak wejść do katalogu docelowego.

W kopii nie ma jawnych kluczy: klucz główny nigdy nie trafia na dysk, a blob mapowań i sekrety TOTP
są już zaszyfrowane kluczem głównym. Cała kopia jest dodatkowo szyfrowana kluczem kopii.
Sesje nie wchodzą do kopii. Po imporcie magazyn otwiera się HASŁEM GŁÓWNYM źródłowego magazynu.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import struct
from collections.abc import Iterable, Iterator
from contextlib import closing, suppress
from pathlib import Path
from typing import BinaryIO

from . import config
from .audit import audit
from .crypto import MIN_SALT_LEN, NONCE_LEN, TAG_LEN, decrypt_blob, derive_key, encrypt_blob
from .db import open_db
from .errors import ConfigError, DecryptionError, SecurityError

MAGIC = b"ANONSBAK"
VERSION = 1
BLOCK_SIZE = 4 * 1024 * 1024
_HEADER = struct.Struct(">8sH16sI")
_BLOCK_OVERHEAD = NONCE_LEN + TAG_LEN
_MIN_BLOCK = _BLOCK_OVERHEAD + 1
_CHUNK = 1024 * 1024
_MAX_NAME_LEN = 64
ENTRY_NAMES = ("security.db", "audit.anchor", "master.salt", "master.check")
_REQUIRED = ("security.db", "master.salt", "master.check")
_TABLES = {"mappings", "users", "sessions", "audit"}
_SQLITE_MAGIC = b"SQLite format 3\x00"

_MSG_INVALID = "Błędne hasło kopii albo kopia jest uszkodzona."
_MSG_FORMAT = "To nie jest plik kopii zapasowej albo wersja formatu nie jest obsługiwana."
_MSG_UNSAFE = "Kopia zawiera niedozwolony wpis i nie została zaimportowana."
_MSG_NOT_EMPTY = "Katalog docelowy importu musi istnieć jako pusty katalog albo nie istnieć."
_MSG_EXISTS = "Plik kopii już istnieje. Podaj nową nazwę, kopia nie nadpisuje plików."
_MSG_FAILED = "Operacja na kopii zapasowej nie powiodła się. Nic nie zostało zmienione."


def _error(message: str, code: str) -> SecurityError:
    return SecurityError(message, code=code)


def _aad(header: bytes, number: int, last: bool) -> bytes:
    return header + struct.pack(">QB", number, 1 if last else 0)


# --- zapis ------------------------------------------------------------------------------------
def _inner_chunks(entries: Iterable[tuple[str, Path]]) -> Iterator[bytes]:
    """Strumień wpisów (nagłówek wpisu, dane porcjami po 1 MiB, znacznik końca)."""
    for name, path in entries:
        raw_name = name.encode("utf-8")
        yield struct.pack(">H", len(raw_name)) + raw_name + struct.pack(">Q", path.stat().st_size)
        with path.open("rb") as fh:
            while chunk := fh.read(_CHUNK):
                yield chunk
    yield struct.pack(">H", 0)


def _write_archive(
    dest: Path, key: bytes, salt: bytes, entries: Iterable[tuple[str, Path]]
) -> None:
    """Zapisuje plik kopii pod `dest` (O_EXCL, 0600, fsync). Pamięć: jeden blok naraz."""
    header = _HEADER.pack(MAGIC, VERSION, salt, BLOCK_SIZE)
    fd = os.open(dest, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(header)
        number = 0
        buffer = bytearray()

        def emit(plain: bytes, last: bool) -> None:
            nonlocal number
            blob = encrypt_blob(plain, key, _aad(header, number, last))
            out.write(struct.pack(">I", len(blob)))
            out.write(blob)
            number += 1

        for chunk in _inner_chunks(entries):
            buffer += chunk
            while len(buffer) > BLOCK_SIZE:  # ostrzej: po bloku zawsze zostaje bajt na „ostatni”
                emit(bytes(buffer[:BLOCK_SIZE]), False)
                del buffer[:BLOCK_SIZE]
        emit(bytes(buffer), True)
        out.flush()
        os.fsync(out.fileno())


def _snapshot(data_dir: Path, work: Path) -> list[tuple[str, Path]]:
    """Spójna migawka magazynu w `work` (wołać pod `config.guard`). Sesje nie wchodzą do kopii.

    Kotwica jest kopiowana PRZED bazą: log może być dłuższy od kotwicy, nigdy krótszy."""
    entries: list[tuple[str, Path]] = []
    anchor = data_dir / "audit.anchor"
    if anchor.exists():
        shutil.copyfile(anchor, work / "audit.anchor")
        entries.append(("audit.anchor", work / "audit.anchor"))
    snap = work / "security.db"
    with (
        closing(open_db(data_dir / "security.db")) as src,
        closing(sqlite3.connect(snap, isolation_level=None)) as dst,
    ):
        src.backup(dst)
        dst.execute("DELETE FROM sessions")
        dst.execute("VACUUM")  # usuwa ślady skrótów tokenów z wolnych stron
    entries.insert(0, ("security.db", snap))
    for name in ("master.salt", "master.check"):
        shutil.copyfile(data_dir / name, work / name)
        entries.append((name, work / name))
    return entries


def export_backup(path: str | os.PathLike[str], passphrase: str) -> None:
    """Zapisuje zaszyfrowaną kopię całego magazynu (mapowania, użytkownicy, audyt) do pliku `path`.

    `passphrase` to hasło kopii (NFC, 1-1024 znaków), niezależne od hasła głównego. Plik nie może
    istnieć ani leżeć w katalogu danych. Zapis atomowy (plik tymczasowy obok, `os.replace`).
    Dopisuje wpis audytu `backup_exported`; gdyby audyt się nie udał, kopia jest usuwana.
    SecurityError: `backup_target_exists`, `backup_failed`; ConfigError: `passphrase_invalid`."""
    prepared = config.prepare_passphrase(passphrase)
    dest = Path(path)
    with config.guard:
        data_dir = config.data_dir()
        if dest.exists() or dest.is_symlink():
            raise _error(_MSG_EXISTS, "backup_target_exists")
        if not dest.parent.is_dir() or data_dir.resolve() in dest.resolve().parents:
            raise _error(_MSG_FAILED, "backup_failed")
        salt = os.urandom(MIN_SALT_LEN)
        key = derive_key(prepared, salt)
        work = data_dir / f"backup.tmp-{os.urandom(6).hex()}"
        tmp_out = dest.with_name(f"{dest.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp")
        try:
            work.mkdir(mode=0o700)
            _write_archive(tmp_out, key, salt, _snapshot(data_dir, work))
            os.replace(tmp_out, dest)
        except (OSError, sqlite3.Error) as exc:
            raise _error(_MSG_FAILED, "backup_failed") from exc
        finally:
            shutil.rmtree(work, ignore_errors=True)
            with suppress(OSError):
                tmp_out.unlink(missing_ok=True)
        try:
            audit("backup_exported", "system", None, {"files": len(ENTRY_NAMES)})
        except BaseException:
            with suppress(OSError):
                dest.unlink(missing_ok=True)
            raise


# --- odczyt -----------------------------------------------------------------------------------
def _read_header(fh: BinaryIO) -> tuple[bytes, bytes]:
    raw = fh.read(_HEADER.size)
    if len(raw) != _HEADER.size:
        raise _error(_MSG_FORMAT, "backup_format")
    magic, version, salt, block_size = _HEADER.unpack(raw)
    if magic != MAGIC or version != VERSION or block_size != BLOCK_SIZE:
        raise _error(_MSG_FORMAT, "backup_format")
    return raw, salt


def _plain_blocks(fh: BinaryIO, header: bytes, key: bytes) -> Iterator[bytes]:
    """Odszyfrowane bloki po kolei. Każde odstępstwo od formatu to `backup_invalid`."""
    number = 0
    while True:
        raw_len = fh.read(4)
        if len(raw_len) != 4:  # koniec pliku bez bloku „ostatni” = obcięcie
            raise _error(_MSG_INVALID, "backup_invalid")
        (size,) = struct.unpack(">I", raw_len)
        if not _MIN_BLOCK <= size <= BLOCK_SIZE + _BLOCK_OVERHEAD:
            raise _error(_MSG_INVALID, "backup_invalid")
        blob = fh.read(size)
        if len(blob) != size:
            raise _error(_MSG_INVALID, "backup_invalid")
        last = fh.read(1) == b""
        if not last:
            fh.seek(-1, os.SEEK_CUR)
            if size != BLOCK_SIZE + _BLOCK_OVERHEAD:  # tylko ostatni blok może być krótszy
                raise _error(_MSG_INVALID, "backup_invalid")
        try:
            yield decrypt_blob(blob, key, _aad(header, number, last))
        except DecryptionError:
            raise _error(_MSG_INVALID, "backup_invalid") from None
        if last:
            return
        number += 1


class _Extractor:
    """Rozpakowuje strumień wpisów do katalogu `directory` (maszyna stanów, bez buforowania)."""

    def __init__(self, directory: Path) -> None:
        self._dir = directory
        self._buf = bytearray()
        self._state = "len"
        self._need = 2
        self._seen: set[str] = set()
        self._fh: BinaryIO | None = None
        self._remaining = 0

    def feed(self, data: bytes) -> None:
        view = memoryview(data)
        pos = 0
        while pos < len(view):
            if self._state == "done":
                raise _error(_MSG_INVALID, "backup_invalid")  # bajty po znaczniku końca
            if self._state == "body":
                assert self._fh is not None
                take = min(self._remaining, len(view) - pos)
                self._fh.write(view[pos : pos + take])
                pos += take
                self._remaining -= take
                if self._remaining == 0:
                    self._close_entry()
                continue
            take = min(self._need - len(self._buf), len(view) - pos)
            self._buf += view[pos : pos + take]
            pos += take
            if len(self._buf) == self._need:
                self._advance()

    def _close_entry(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None
        self._state, self._need = "len", 2

    def _advance(self) -> None:
        field = bytes(self._buf)
        self._buf.clear()
        if self._state == "len":
            (length,) = struct.unpack(">H", field)
            if length == 0:
                self._state = "done"
            elif length > _MAX_NAME_LEN:
                raise _error(_MSG_UNSAFE, "backup_unsafe_entry")
            else:
                self._state, self._need = "name", length
        elif self._state == "name":
            try:
                name = field.decode("ascii")
            except UnicodeDecodeError:
                raise _error(_MSG_UNSAFE, "backup_unsafe_entry") from None
            if name not in ENTRY_NAMES or name in self._seen:
                raise _error(_MSG_UNSAFE, "backup_unsafe_entry")
            self._seen.add(name)
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            self._fh = os.fdopen(os.open(self._dir / name, flags, 0o600), "wb")
            self._state, self._need = "size", 8
        else:  # "size"
            (self._remaining,) = struct.unpack(">Q", field)
            if self._remaining == 0:
                self._close_entry()
            else:
                self._state = "body"

    def finish(self) -> None:
        self.abort()
        if self._state != "done":
            raise _error(_MSG_INVALID, "backup_invalid")

    def abort(self) -> None:
        if self._fh is not None:
            self._fh.close()
            self._fh = None


def _verify_extracted(directory: Path) -> None:
    """Sprawdza rozpakowany magazyn, zanim cokolwiek zostanie podmienione."""
    for name in _REQUIRED:
        if not (directory / name).is_file():
            raise _error(_MSG_INVALID, "backup_invalid")
    if (directory / "master.salt").stat().st_size < MIN_SALT_LEN:
        raise _error(_MSG_INVALID, "backup_invalid")
    if (directory / "master.check").stat().st_size < _MIN_BLOCK:
        raise _error(_MSG_INVALID, "backup_invalid")
    db_path = directory / "security.db"
    with db_path.open("rb") as fh:
        if fh.read(len(_SQLITE_MAGIC)) != _SQLITE_MAGIC:
            raise _error(_MSG_INVALID, "backup_invalid")
    try:
        with closing(sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)) as conn:
            ok = conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    except sqlite3.Error:
        raise _error(_MSG_INVALID, "backup_invalid") from None
    if not ok or not _TABLES <= tables:
        raise _error(_MSG_INVALID, "backup_invalid")


def _resolve_target(target_dir: str | os.PathLike[str] | None) -> Path:
    raw = target_dir if target_dir is not None else os.environ.get(config.ENV_DIR)
    if not raw:
        raise ConfigError(f"Brak katalogu docelowego (argument lub {config.ENV_DIR}).")
    return Path(raw)


def _check_target_empty(target: Path) -> None:
    if target.is_symlink():
        raise _error(_MSG_NOT_EMPTY, "backup_target_not_empty")
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise _error(_MSG_NOT_EMPTY, "backup_target_not_empty")


def import_backup(
    path: str | os.PathLike[str],
    passphrase: str,
    target_dir: str | os.PathLike[str] | None = None,
) -> None:
    """Odtwarza magazyn z pliku kopii do PUSTEGO katalogu (domyślnie `ANON_SECURITY_DIR`).

    Najpierw rozpakowanie i weryfikacja w katalogu tymczasowym obok celu, potem podmiana.
    Błąd w dowolnym punkcie: cel bez zmian, brak plików tymczasowych. Moduł nie musi być
    skonfigurowany. Po imporcie `configure()` otwiera magazyn hasłem głównym źródła kopii.
    SecurityError: `backup_format`, `backup_invalid` (złe hasło lub uszkodzenie),
    `backup_unsafe_entry`, `backup_target_not_empty`, `backup_failed`."""
    prepared = config.prepare_passphrase(passphrase)
    target = _resolve_target(target_dir)
    _check_target_empty(target)
    work = target.parent / f".{target.name}.import-{os.urandom(6).hex()}"
    extractor: _Extractor | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        work.mkdir(mode=0o700)
        with Path(path).open("rb") as fh:
            header, salt = _read_header(fh)
            key = derive_key(prepared, salt)
            extractor = _Extractor(work)
            for plain in _plain_blocks(fh, header, key):
                extractor.feed(plain)
        extractor.finish()
        _verify_extracted(work)
        _check_target_empty(target)  # ponowne sprawdzenie tuż przed podmianą
        removed = target.exists()
        if removed:
            target.rmdir()  # pusty katalog: rename na istniejący katalog nie działa na Windows
        try:
            os.replace(work, target)
        except OSError:
            if removed:
                target.mkdir(exist_ok=True)  # przywracamy pusty katalog użytkownika
            raise
    except OSError as exc:
        raise _error(_MSG_FAILED, "backup_failed") from exc
    finally:
        if extractor is not None:
            extractor.abort()
        shutil.rmtree(work, ignore_errors=True)
