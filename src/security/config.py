"""Konfiguracja modułu: katalog danych i klucz główny.

Klucz główny jest wyprowadzany z hasła głównego (scrypt) i NIGDY nie trafia na dysk.
Hasło pochodzi z argumentu `configure()` albo ze zmiennej środowiskowej
ANON_MASTER_PASSPHRASE. Katalog: argument albo ANON_SECURITY_DIR.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .crypto import decrypt_blob, derive_key, encrypt_blob
from .errors import ConfigError, DecryptionError

ENV_DIR = "ANON_SECURITY_DIR"
ENV_PASS = "ANON_MASTER_PASSPHRASE"  # noqa: S105 (nazwa zmiennej, nie sekret)
_SALT_FILE = "master.salt"
_CHECK_FILE = "master.check"
_CHECK_PLAINTEXT = b"anon-security-v1"


@dataclass(frozen=True)
class _State:
    data_dir: Path
    master_key: bytes


_state: _State | None = None


def now() -> float:
    """Zegar modułu (wydzielony, by testy mogły go podmieniać)."""
    return time.time()


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Zapis atomowy: plik tymczasowy w tym samym katalogu, fsync, `os.replace`.

    Plik powstaje z trybem 0600 (POSIX). Na Windows `mode` w `os.open` jest ignorowany poza
    flagą tylko-do-odczytu, więc ochronę zapewniają uprawnienia katalogu użytkownika (README)."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def configure(
    data_dir: str | os.PathLike[str] | None = None, passphrase: str | None = None
) -> None:
    """Inicjalizuje moduł. Przy pierwszym uruchomieniu tworzy sól i znacznik poprawności hasła."""
    global _state
    d = data_dir or os.environ.get(ENV_DIR)
    p = passphrase if passphrase is not None else os.environ.get(ENV_PASS)
    if not d:
        raise ConfigError(f"Brak katalogu danych (argument lub {ENV_DIR}).")
    if not p:
        raise ConfigError(f"Brak hasła głównego (argument lub {ENV_PASS}).")

    path = Path(d)
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:  # np. system plików bez uprawnień POSIX
        pass

    salt_path = path / _SALT_FILE
    if salt_path.exists():
        salt = salt_path.read_bytes()
    else:
        salt = os.urandom(16)
        atomic_write_bytes(salt_path, salt)
    master = derive_key(p, salt)

    check_path = path / _CHECK_FILE
    if check_path.exists():
        try:
            ok = decrypt_blob(check_path.read_bytes(), master) == _CHECK_PLAINTEXT
        except DecryptionError:
            ok = False
        if not ok:
            raise ConfigError("Błędne hasło główne.")
    else:
        atomic_write_bytes(check_path, encrypt_blob(_CHECK_PLAINTEXT, master))

    _state = _State(path, master)


def reset() -> None:
    """Usuwa klucz z pamięci (np. po zakończeniu pracy)."""
    global _state
    _state = None


def _get() -> _State:
    if _state is None:
        raise ConfigError("Moduł nieskonfigurowany: wywołaj security.configure().")
    return _state


def data_dir() -> Path:
    return _get().data_dir


def subkey(purpose: str) -> bytes:
    """Niezależne podklucze (HKDF) dla magazynu, TOTP, audytu i sesji."""
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"anon-security/" + purpose.encode()
    ).derive(_get().master_key)
