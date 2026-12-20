"""Konfiguracja modułu: katalog danych i klucz główny.

Klucz główny jest wyprowadzany z hasła głównego (scrypt) i NIGDY nie trafia na dysk.
Hasło pochodzi z argumentu `configure()` albo ze zmiennej środowiskowej
ANON_MASTER_PASSPHRASE. Katalog: argument albo ANON_SECURITY_DIR.

Hasło główne: tekst 1-1024 znaków, normalizowany do NFC (te same reguły przy `configure()`
i `rotate_master_key()`). Magazyny utworzone przed wprowadzeniem NFC otwierają się dalej:
gdy forma NFC nie pasuje, próbujemy hasła dokładnie tak, jak je podano.

`guard` to blokada modułu: każde połączenie z bazą (`db.connect`) trzyma ją, więc rotacja klucza
(`rotation.py`) wyklucza wszystkie inne operacje na magazynie na czas swojej pracy.
"""

from __future__ import annotations

import hmac
import os
import threading
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import recovery
from .crypto import MIN_SALT_LEN, decrypt_blob, derive_key, encrypt_blob
from .errors import ConfigError, DecryptionError

ENV_DIR = "ANON_SECURITY_DIR"
ENV_PASS = "ANON_MASTER_PASSPHRASE"
MAX_PASSPHRASE_LEN = 1024
SALT_FILE = "master.salt"
CHECK_FILE = "master.check"
_CHECK_PLAINTEXT = b"anon-security-v1"

guard = threading.RLock()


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


def prepare_passphrase(passphrase: object) -> str:
    """Hasło główne w formie NFC. ConfigError `passphrase_invalid`: nie tekst, puste albo
    dłuższe niż `MAX_PASSPHRASE_LEN` znaków."""
    if not isinstance(passphrase, str) or not passphrase:
        raise ConfigError("Hasło główne musi być niepustym tekstem.", code="passphrase_invalid")
    normalized = unicodedata.normalize("NFC", passphrase)
    if len(normalized) > MAX_PASSPHRASE_LEN:
        raise ConfigError(
            f"Hasło główne może mieć najwyżej {MAX_PASSPHRASE_LEN} znaków.",
            code="passphrase_invalid",
        )
    return normalized


def open_master(passphrase: str, salt: bytes, check: bytes) -> bytes | None:
    """Klucz główny, jeśli hasło pasuje do znacznika `master.check`, inaczej None.

    Najpierw forma NFC, potem (zgodność wsteczna) hasło dokładnie tak, jak je podano."""
    prepared = prepare_passphrase(passphrase)
    for candidate in dict.fromkeys((prepared, passphrase)):
        key = derive_key(candidate, salt)
        try:
            if decrypt_blob(check, key) == _CHECK_PLAINTEXT:
                return key
        except DecryptionError:
            continue
    return None


def make_check(master_key: bytes) -> bytes:
    """Zawartość `master.check` dla danego klucza głównego."""
    return encrypt_blob(_CHECK_PLAINTEXT, master_key)


def configure(
    data_dir: str | os.PathLike[str] | None = None, passphrase: str | None = None
) -> None:
    """Inicjalizuje moduł. Przy pierwszym uruchomieniu tworzy sól i znacznik poprawności hasła.

    Przy starcie wycofuje przerwaną rotację klucza (`recovery`). ConfigError
    `rotation_in_progress`, gdy rotacja trwa w innym procesie."""
    global _state
    d = data_dir or os.environ.get(ENV_DIR)
    p = passphrase if passphrase is not None else os.environ.get(ENV_PASS)
    if not d:
        raise ConfigError(f"Brak katalogu danych (argument lub {ENV_DIR}).")
    if not p:
        raise ConfigError(f"Brak hasła głównego (argument lub {ENV_PASS}).")
    prepared = prepare_passphrase(p)

    path = Path(d)
    path.mkdir(parents=True, exist_ok=True)
    try:
        path.chmod(0o700)
    except OSError:  # np. system plików bez uprawnień POSIX
        pass

    with guard, recovery.exclusive(path):
        recovery.recover_locked(path)
        salt_path = path / SALT_FILE
        if salt_path.exists():
            salt = salt_path.read_bytes()
        else:
            salt = os.urandom(MIN_SALT_LEN)
            atomic_write_bytes(salt_path, salt)

        check_path = path / CHECK_FILE
        if check_path.exists():
            master = open_master(p, salt, check_path.read_bytes())
            if master is None:
                raise ConfigError("Błędne hasło główne.")
        else:
            master = derive_key(prepared, salt)
            atomic_write_bytes(check_path, make_check(master))

        _state = _State(path, master)


def reset() -> None:
    """Usuwa klucz z pamięci (np. po zakończeniu pracy)."""
    global _state
    with guard:
        _state = None


def replace_state(data_dir: Path, master_key: bytes) -> None:
    """Podmienia katalog i klucz w pamięci. Tylko dla rotacji klucza, pod `guard`."""
    global _state
    _state = _State(data_dir, master_key)


def master_matches(master_key: bytes) -> bool:
    """Czy podany klucz to klucz główny skonfigurowanego modułu (porównanie stałoczasowe)."""
    return hmac.compare_digest(master_key, _get().master_key)


def _get() -> _State:
    if _state is None:
        raise ConfigError("Moduł nieskonfigurowany: wywołaj security.configure().")
    return _state


def data_dir() -> Path:
    return _get().data_dir


def derive_subkey(master_key: bytes, purpose: str) -> bytes:
    """Niezależny podklucz (HKDF) dla magazynu, TOTP, audytu i sesji."""
    return HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"anon-security/" + purpose.encode()
    ).derive(master_key)


def subkey(purpose: str) -> bytes:
    """Podklucz bieżącego klucza głównego (patrz `derive_subkey`)."""
    return derive_subkey(_get().master_key, purpose)
