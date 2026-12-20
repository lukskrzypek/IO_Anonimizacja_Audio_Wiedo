"""Rotacja hasła głównego: nowy magazyn budowany obok starego, weryfikacja, podmiana plików.

Zmiana klucza głównego zmienia WSZYSTKIE podklucze (HKDF), więc rotacja przepisuje:
- mapowania (nowa sól `master.salt`, nowy nonce każdego wpisu),
- sekrety TOTP użytkowników,
- log audytowy (łańcuch HMAC liczony od nowa, nowa kotwica, pseudonimy użytkowników
  przeliczone dla loginów istniejących w tabeli `users`; pseudonimy usuniętych użytkowników
  zostają w starej postaci, bo nie da się ich odtworzyć) i dopisuje wpis `master_rotated`.
Sesje NIE są przenoszone: po rotacji wszyscy logują się ponownie.

Przebieg (wszystko pod `config.guard` i blokadą katalogu `recovery.exclusive`):
1. sprawdzenie starego hasła (bez żadnych zmian na dysku, gdy błędne),
2. budowa nowego magazynu w `rotation.new/`,
3. weryfikacja przez publiczne ścieżki (`load_mapping`, `verify_audit_chain`) na nowym magazynie,
4. kopia starych plików do `rotation.bak/`, podmiana plików, zatwierdzenie (`bak` -> `done`).
Błąd na dowolnym etapie wycofuje stan (stare hasło działa, nic nie zginęło, brak plików
tymczasowych). Przerwany proces: `configure()` wycofuje niezatwierdzoną rotację (`recovery`).

Granica: inny PROCES używający tego samego katalogu w czasie rotacji nie jest blokowany
(blokada `guard` działa w obrębie procesu), więc przed rotacją trzeba go zatrzymać.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from . import config, recovery, store
from .audit import GENESIS, _hash, append, user_ref, verify_audit_chain
from .crypto import MIN_SALT_LEN, decrypt_blob, derive_key, encrypt_blob
from .db import open_db
from .errors import AuthenticationError, ConfigError, SecurityError

_WRONG_OLD = "Błędne dotychczasowe hasło główne."
_WRONG_OLD_CODE = "wrong_master_passphrase"
_FAILED = "Nie udało się zmienić hasła głównego. Stan sprzed zmiany został zachowany."
_FAILED_CODE = "rotation_failed"
_BROKEN_AUDIT = "Log audytowy jest uszkodzony. Rotacja przerwana, by nie zatuszować manipulacji."
_USER_COLUMNS = (
    "login, pw_hash, totp_secret, role, failed, locked_until, last_totp_step, created, lock_level"
)
_SWAP_ORDER = ("security.db", "audit.anchor", "master.salt", "master.check")


def _digest(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def _verify_old(old_passphrase: object, directory: Path) -> bytes:
    """Klucz główny z dysku dla podanego starego hasła; AuthenticationError, gdy błędne."""
    wrong = AuthenticationError(_WRONG_OLD, code=_WRONG_OLD_CODE)
    try:
        config.prepare_passphrase(old_passphrase)
    except ConfigError:
        raise wrong from None
    try:
        salt = (directory / config.SALT_FILE).read_bytes()
        check = (directory / config.CHECK_FILE).read_bytes()
    except OSError:
        raise ConfigError("Magazyn kluczy jest niekompletny.", code="config_invalid") from None
    assert isinstance(old_passphrase, str)  # sprawdzone przez prepare_passphrase
    key = config.open_master(old_passphrase, salt, check)
    if key is None:
        raise wrong
    if not config.master_matches(key):
        raise ConfigError(
            "Konfiguracja modułu jest nieaktualna: uruchom security.configure() ponownie.",
            code="config_stale",
        )
    return key


def _copy_mappings(
    old: sqlite3.Connection, new: sqlite3.Connection, old_master: bytes, new_master: bytes
) -> dict[tuple[str, str], bytes]:
    """Przepisuje mapowania; zwraca skróty SHA-256 jawnych treści (do weryfikacji)."""
    old_key = config.derive_subkey(old_master, "store")
    new_key = config.derive_subkey(new_master, "store")
    digests: dict[tuple[str, str], bytes] = {}
    new.execute("BEGIN")
    for job_id, det_id, blob in old.execute(
        "SELECT job_id, det_id, blob FROM mappings ORDER BY job_id, det_id"
    ):
        aad = f"{job_id}\x00{det_id}".encode()
        plain = decrypt_blob(blob, old_key, aad)
        digests[(job_id, det_id)] = _digest(plain)
        new.execute(
            "INSERT INTO mappings (job_id, det_id, blob) VALUES (?,?,?)",
            (job_id, det_id, encrypt_blob(plain, new_key, aad)),
        )
    new.execute("COMMIT")
    return digests


def _copy_users(
    old: sqlite3.Connection, new: sqlite3.Connection, old_master: bytes, new_master: bytes
) -> dict[str, bytes]:
    """Przepisuje użytkowników z sekretem TOTP zaszyfrowanym nowym kluczem."""
    old_key = config.derive_subkey(old_master, "totp")
    new_key = config.derive_subkey(new_master, "totp")
    digests: dict[str, bytes] = {}
    new.execute("BEGIN")
    for row in old.execute(f"SELECT {_USER_COLUMNS} FROM users ORDER BY login"):
        login, secret_blob = row[0], row[2]
        secret = decrypt_blob(secret_blob, old_key, login.encode())
        digests[login] = _digest(secret)
        new.execute(
            f"INSERT INTO users ({_USER_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?)",
            (row[0], row[1], encrypt_blob(secret, new_key, login.encode()), *row[3:]),
        )
    new.execute("COMMIT")
    return digests


def _copy_audit(
    old: sqlite3.Connection,
    new: sqlite3.Connection,
    old_master: bytes,
    counts: dict[str, int],
) -> int:
    """Przelicza łańcuch logu nowym kluczem i dopisuje `master_rotated`.

    Wywoływać przy przełączonym stanie modułu na nowy klucz (`_hash`, `user_ref`).
    Zwraca liczbę wpisów nowego logu."""
    old_ref_key = config.derive_subkey(old_master, "audit-user")
    refs: dict[str, str] = {}
    for (login,) in old.execute("SELECT login FROM users"):
        old_ref = hmac.new(old_ref_key, login.encode(), hashlib.sha256).hexdigest()[:16]
        refs[old_ref] = user_ref(login)

    prev = GENESIS
    total = 0
    new.execute("BEGIN")
    rows = old.execute(
        "SELECT id, ts, event, user_ref, job_id, details FROM audit ORDER BY id"
    ).fetchall()
    for row_id, ts, event, uref, job_id, details in rows:
        uref = refs.get(uref, uref)
        h = _hash(prev, ts, event, uref, job_id, details)
        new.execute(
            "INSERT INTO audit (id, ts, event, user_ref, job_id, details, prev_hash, hash)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (row_id, ts, event, uref, job_id, details, prev, h),
        )
        prev = h
        total += 1
    append(new, "master_rotated", "system", None, counts)
    new.execute("COMMIT")
    return total + 1


def _verify_new(
    new_dir: Path,
    mapping_digests: dict[tuple[str, str], bytes],
    user_digests: dict[str, bytes],
    audit_count: int,
    new_passphrase: str,
    new_salt: bytes,
    new_master: bytes,
) -> None:
    """Sprawdza nowy magazyn publicznymi ścieżkami (stan modułu wskazuje już na `new_dir`)."""
    for (job_id, det_id), expected in mapping_digests.items():
        if not hmac.compare_digest(_digest(store.load_mapping(job_id, det_id)), expected):
            raise SecurityError(_FAILED, code=_FAILED_CODE)
    totp_key = config.subkey("totp")
    with closing(open_db(new_dir / "security.db")) as conn:
        n_maps = conn.execute("SELECT COUNT(*) FROM mappings").fetchone()[0]
        n_audit = conn.execute("SELECT COUNT(*) FROM audit").fetchone()[0]
        secrets = {r[0]: r[1] for r in conn.execute("SELECT login, totp_secret FROM users")}
    if n_maps != len(mapping_digests) or n_audit != audit_count:
        raise SecurityError(_FAILED, code=_FAILED_CODE)
    if secrets.keys() != user_digests.keys():
        raise SecurityError(_FAILED, code=_FAILED_CODE)
    for login, blob in secrets.items():
        plain = decrypt_blob(blob, totp_key, login.encode())
        if not hmac.compare_digest(_digest(plain), user_digests[login]):
            raise SecurityError(_FAILED, code=_FAILED_CODE)
    if not verify_audit_chain():
        raise SecurityError(_FAILED, code=_FAILED_CODE)
    check = (new_dir / config.CHECK_FILE).read_bytes()
    salt = (new_dir / config.SALT_FILE).read_bytes()
    if salt != new_salt or config.open_master(new_passphrase, salt, check) != new_master:
        raise SecurityError(_FAILED, code=_FAILED_CODE)


def _swap(directory: Path, new_dir: Path) -> None:
    """Kopia starych plików, podmiana, zatwierdzenie (zmiana nazwy `bak` na `done`)."""
    bak_tmp = directory / recovery.BAK_TMP_DIR
    bak_tmp.mkdir(mode=0o700)
    for name in recovery.MANAGED_FILES:
        if (directory / name).exists():
            recovery.link_or_copy(directory / name, bak_tmp / name)
    os.replace(bak_tmp, directory / recovery.BAK_DIR)
    for name in _SWAP_ORDER:
        os.replace(new_dir / name, directory / name)
    os.replace(directory / recovery.BAK_DIR, directory / recovery.DONE_DIR)  # punkt zatwierdzenia


def rotate_master_key(old_passphrase: str, new_passphrase: str) -> None:
    """Zmienia hasło główne i przeszyfrowuje cały magazyn (patrz opis modułu).

    Błędne stare hasło: AuthenticationError (kod `wrong_master_passphrase`), dysk bez zmian.
    Nowe hasło niezgodne z zasadami: ConfigError (`passphrase_invalid`). Błąd w trakcie:
    stan sprzed rotacji (SecurityError `rotation_failed` dla błędów dysku/bazy).
    Po sukcesie moduł działa na nowym kluczu, a wszystkie sesje są unieważnione."""
    new_prepared = config.prepare_passphrase(new_passphrase)
    with config.guard:
        previous_dir = config.data_dir()
        previous_master = config._get().master_key
        with recovery.exclusive(previous_dir):
            recovery.recover_locked(previous_dir)
            old_master = _verify_old(old_passphrase, previous_dir)
            if not verify_audit_chain():
                raise SecurityError(_BROKEN_AUDIT, code="audit_chain_invalid")
            new_salt = os.urandom(MIN_SALT_LEN)
            new_master = derive_key(new_prepared, new_salt)
            new_dir = previous_dir / recovery.NEW_DIR
            try:
                new_dir.mkdir(mode=0o700)
                try:
                    _build_and_verify(
                        previous_dir, new_dir, old_master, new_master, new_salt, new_prepared
                    )
                finally:
                    config.replace_state(previous_dir, previous_master)
                _swap(previous_dir, new_dir)
            except BaseException as exc:
                try:
                    recovery.recover_locked(previous_dir)
                except OSError:  # niedokończone wycofanie dokończy configure() przy starcie
                    pass
                if isinstance(exc, OSError | sqlite3.Error):
                    raise SecurityError(_FAILED, code=_FAILED_CODE) from None
                raise
            config.replace_state(previous_dir, new_master)
            recovery.cleanup(previous_dir)


def _build_and_verify(
    directory: Path,
    new_dir: Path,
    old_master: bytes,
    new_master: bytes,
    new_salt: bytes,
    new_passphrase: str,
) -> None:
    config.replace_state(new_dir, new_master)  # audit._hash i user_ref liczą nowym kluczem
    with (
        closing(open_db(directory / "security.db")) as old,
        closing(open_db(new_dir / "security.db")) as new,
    ):
        mapping_digests = _copy_mappings(old, new, old_master, new_master)
        user_digests = _copy_users(old, new, old_master, new_master)
        counts = {"mappings": len(mapping_digests), "users": len(user_digests)}
        audit_count = _copy_audit(old, new, old_master, counts)
    config.atomic_write_bytes(new_dir / config.SALT_FILE, new_salt)
    config.atomic_write_bytes(new_dir / config.CHECK_FILE, config.make_check(new_master))
    _verify_new(
        new_dir, mapping_digests, user_digests, audit_count, new_passphrase, new_salt, new_master
    )
