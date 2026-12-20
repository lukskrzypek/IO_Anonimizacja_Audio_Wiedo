"""Rotacja klucza: blokada między procesami i wycofanie przerwanej podmiany plików.

Podmiana magazynu to cztery pliki (`MANAGED_FILES`), których nie da się zamienić jedną operacją.
Dlatego stare pliki są przed podmianą zachowane w `rotation.bak/`, a zatwierdzeniem rotacji jest
atomowa zmiana nazwy `rotation.bak` -> `rotation.done`:

- `rotation.bak/` istnieje: rotacja nie została zatwierdzona, więc przywracamy stare pliki
  (operacja idempotentna, kopia zostaje nietknięta do końca przywracania),
- `rotation.done/` istnieje: rotacja zakończyła się sukcesem, wystarczy posprzątać.

Wycofanie robi `configure()` przy starcie oraz sama rotacja po błędzie. Blokada pliku
(`rotation.lock`, zwalniana przez system także po awarii procesu) chroni przed wycofaniem rotacji,
która właśnie trwa w innym procesie.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from .errors import ConfigError

MANAGED_FILES = ("security.db", "audit.anchor", "master.check", "master.salt")
LOCK_FILE = "rotation.lock"
NEW_DIR = "rotation.new"  # nowy magazyn budowany obok starego
BAK_TMP_DIR = "rotation.bak.tmp"  # kopia w trakcie tworzenia (nigdy nie jest podstawą wycofania)
BAK_DIR = "rotation.bak"  # kompletna kopia starych plików
DONE_DIR = "rotation.done"  # rotacja zatwierdzona, do usunięcia
_RESTORE_SUFFIX = ".restore.tmp"
_BUSY = "Trwa rotacja klucza w innym procesie. Spróbuj ponownie za chwilę."

if sys.platform == "win32":
    import msvcrt

    def _lock(fd: int) -> None:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def exclusive(directory: Path) -> Iterator[None]:
    """Wyłączna blokada katalogu danych między procesami. ConfigError `rotation_in_progress`,
    gdy trzyma ją inny proces (albo inny uchwyt w tym procesie)."""
    fd = os.open(directory / LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            _lock(fd)
        except OSError:
            raise ConfigError(_BUSY, code="rotation_in_progress") from None
        try:
            yield
        finally:
            with suppress(OSError):
                _unlock(fd)
    finally:
        os.close(fd)


def link_or_copy(source: Path, target: Path) -> None:
    """Twarde dowiązanie (bez kopiowania danych), a gdy system plików go nie wspiera, kopia."""
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


def _restore(backup: Path, directory: Path) -> None:
    """Przywraca pliki z kopii bez jej zużywania: dowiązanie obok celu i `os.replace`."""
    for name in MANAGED_FILES:
        source, target = backup / name, directory / name
        if source.exists():
            staging = directory / (name + _RESTORE_SUFFIX)
            staging.unlink(missing_ok=True)
            link_or_copy(source, staging)
            os.replace(staging, target)
        else:  # w starym stanie tego pliku nie było
            target.unlink(missing_ok=True)


def cleanup(directory: Path) -> None:
    """Usuwa katalogi robocze rotacji. Błędy są pomijane: ponowi je następny start."""
    for name in (NEW_DIR, BAK_TMP_DIR, DONE_DIR):
        shutil.rmtree(directory / name, ignore_errors=True)
    for name in MANAGED_FILES:
        with suppress(OSError):
            (directory / (name + _RESTORE_SUFFIX)).unlink(missing_ok=True)


def recover_locked(directory: Path) -> bool:
    """Wycofuje niezatwierdzoną rotację i sprząta. Wołać pod `exclusive`.

    Zwraca True, gdy przywrócono stare pliki."""
    backup = directory / BAK_DIR
    rolled_back = backup.is_dir()
    if rolled_back:
        _restore(backup, directory)
        shutil.rmtree(directory / DONE_DIR, ignore_errors=True)
        os.replace(backup, directory / DONE_DIR)  # koniec wycofania: kopia przestaje być podstawą
    cleanup(directory)
    return rolled_back
