"""Użytkownicy: hasło (scrypt), TOTP, blokada po błędach, sesje w bazie, ponowne 2FA przy restore.

Sesja to losowy token (256 bitów); w bazie leży tylko jego HMAC. Rola jest czytana z bazy przy
każdym użyciu sesji, więc zmiana roli lub usunięcie konta działa od razu.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import unicodedata
from dataclasses import dataclass

import pyotp

from . import config
from .audit import append, check_job_id
from .crypto import decrypt_blob, encrypt_blob, scrypt_raw
from .db import connect
from .errors import AuthenticationError, AuthorizationError, DecryptionError, UserExistsError

ROLES = ("editor", "authorized")
MIN_PASSWORD_LEN = 10
MAX_PASSWORD_LEN = 1024
MAX_FAILED = 5
LOCK_SECONDS = 300  # pierwsza blokada; każda kolejna (bez udanego logowania) jest 2x dłuższa
MAX_LOCK_SECONDS = 24 * 3600
SESSION_TTL = 8 * 3600
TOTP_INTERVAL = 30
TOTP_DIGITS = 6
RESTORE_WAIT_CODE = "totp_wait_next_code"
_LOGIN = re.compile(r"[A-Za-z0-9_.\-]{3,64}")
_TOKEN = re.compile(r"[0-9a-f]{64}")
_CODE = re.compile(r"[0-9]{6}")  # w str-owych wzorcach [0-9] to wyłącznie ASCII
_PW_N, _PW_R, _PW_P = 2**15, 8, 1
_GENERIC = "Nieprawidłowe dane logowania."


@dataclass(frozen=True)
class Session:
    token: str  # losowy; po stronie serwera liczy się wpis w bazie, nie ten obiekt
    login: str
    role: str  # informacyjnie: autorytatywna jest rola w bazie (patrz `get_session`)
    expires: float


# --- hasła -------------------------------------------------------------------------------------
def _prep_password(password: object) -> bytes | None:
    """NFC + UTF-8. None, gdy to nie tekst albo przekracza limit (nigdy nie rzuca TypeError)."""
    if not isinstance(password, str):
        return None
    norm = unicodedata.normalize("NFC", password)
    if len(norm) > MAX_PASSWORD_LEN:
        return None
    try:
        return norm.encode("utf-8")
    except UnicodeEncodeError:  # samotne surrogaty
        return None


def _hash_password(password: bytes, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    h = scrypt_raw(password, salt, _PW_N, _PW_R, _PW_P, 32, "password_hash")
    b64 = base64.b64encode
    return f"scrypt${_PW_N}${_PW_R}${_PW_P}${b64(salt).decode()}${b64(h).decode()}"


def _verify_password(password: bytes, stored: str) -> bool:
    try:
        _, n, r, p, salt_b64, hash_b64 = stored.split("$")
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(hash_b64)
        h = scrypt_raw(password, salt, int(n), int(r), int(p), len(expected), "password_verify")
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(h, expected)


_dummy: str | None = None


def _dummy_hash() -> str:
    """Hasz-atrapa: nieistniejący login kosztuje tyle samo czasu co błędne hasło istniejącego."""
    global _dummy
    if _dummy is None:
        _dummy = _hash_password(b"dummy-password-for-timing")
    return _dummy


# --- TOTP --------------------------------------------------------------------------------------
def _code_bytes(code: object) -> bytes | None:
    """Kod TOTP: dokładnie 6 cyfr ASCII (bez spacji, bez cyfr Unicode). Inaczej None."""
    if isinstance(code, str) and _CODE.fullmatch(code):
        return code.encode("ascii")
    return None


def _match_totp(secret: str, code: bytes | None, now: float) -> list[int]:
    """Numery kroków czasowych (okno ±1 krok), z którymi zgadza się kod. Porównania na bytes,
    bez wcześniejszego wyjścia (stały czas). Odrzucanie powtórzeń robi wywołujący."""
    probe = code if code is not None else b"-" * TOTP_DIGITS
    totp = pyotp.TOTP(secret, interval=TOTP_INTERVAL)
    steps: list[int] = []
    for off in (-1, 0, 1):
        t = now + off * TOTP_INTERVAL
        if hmac.compare_digest(totp.at(t).encode("ascii"), probe) and code is not None:
            steps.append(int(t // TOTP_INTERVAL))
    return steps


_DUMMY_SECRET = "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP"  # noqa: S105 (atrapa do wyrównania czasu)


def _lock_duration(level: int) -> float:
    return float(min(LOCK_SECONDS * 2 ** min(level, 30), MAX_LOCK_SECONDS))


def _register_failure(
    conn: sqlite3.Connection, login: str, failed: int, level: int, now: float
) -> bool:
    """Zwiększa licznik błędów; po MAX_FAILED blokuje konto na wykładniczo rosnący czas."""
    failed += 1
    if failed >= MAX_FAILED:
        conn.execute(
            "UPDATE users SET failed=0, locked_until=?, lock_level=? WHERE login=?",
            (now + _lock_duration(level), level + 1, login),
        )
        return True
    conn.execute("UPDATE users SET failed=? WHERE login=?", (failed, login))
    return False


# --- sesje -------------------------------------------------------------------------------------
def _token_hash(token: str) -> str:
    return hmac.new(config.subkey("session"), token.encode("ascii"), hashlib.sha256).hexdigest()


def _load_session(conn: sqlite3.Connection, token: object, now: float) -> Session | None:
    """Sesja ważna i nieunieważniona; rola z tabeli `users` (usunięte konto => None)."""
    if not (isinstance(token, str) and _TOKEN.fullmatch(token)):
        return None
    row = conn.execute(
        "SELECT s.login, s.expires, s.revoked, u.role FROM sessions s"
        " JOIN users u ON u.login = s.login WHERE s.token_hash=?",
        (_token_hash(token),),
    ).fetchone()
    if row is None or row[2] or row[1] <= now:
        return None
    return Session(token, row[0], row[3], row[1])


def _new_session(conn: sqlite3.Connection, login: str, role: str, now: float) -> Session:
    token = secrets.token_hex(32)
    expires = now + SESSION_TTL
    conn.execute(
        "INSERT INTO sessions (token_hash, login, issued, expires) VALUES (?,?,?,?)",
        (_token_hash(token), login, now, expires),
    )
    conn.execute("DELETE FROM sessions WHERE expires < ?", (now - 24 * 3600,))  # porządki
    return Session(token, login, role, expires)


def get_session(token: str) -> Session:
    """Zwraca aktualną sesję (rola z bazy). AuthorizationError: nieznana, wygasła, wylogowana,
    konto usunięte albo token w złym formacie."""
    with connect() as conn:
        sess = _load_session(conn, token, config.now())
    if sess is None:
        raise AuthorizationError("Nieprawidłowa lub wygasła sesja.", code="session_invalid")
    return sess


def logout(token: str) -> None:
    """Unieważnia sesję. Idempotentne; nieznany lub źle sformatowany token jest ignorowany."""
    now = config.now()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            sess = _load_session(conn, token, now)
            if sess is not None:
                conn.execute(
                    "UPDATE sessions SET revoked=1 WHERE token_hash=?", (_token_hash(sess.token),)
                )
                append(conn, "logout", sess.login, None, {})
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise


# --- API ---------------------------------------------------------------------------------------
def create_user(login: str, password: str, role: str = "editor") -> str:
    """Tworzy użytkownika; zwraca sekret TOTP (base32) do zakodowania w QR."""
    if not (isinstance(login, str) and _LOGIN.fullmatch(login)):
        raise ValueError("Login: 3-64 znaków [A-Za-z0-9_.-].")
    if not (isinstance(role, str) and role in ROLES):
        raise ValueError(f"Rola musi być jedną z: {ROLES}.")
    pw = _prep_password(password)
    if pw is None:
        raise ValueError(f"Hasło: tekst do {MAX_PASSWORD_LEN} znaków.")
    if len(unicodedata.normalize("NFC", str(password))) < MIN_PASSWORD_LEN:
        raise ValueError(f"Hasło musi mieć co najmniej {MIN_PASSWORD_LEN} znaków.")

    secret = pyotp.random_base32()
    pw_hash = _hash_password(pw)
    with connect() as conn:
        # klucz TOTP pobieramy pod blokadą modułu: rotacja klucza nie zmieni go w trakcie zapisu
        enc_secret = encrypt_blob(secret.encode(), config.subkey("totp"), login.encode())
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "INSERT INTO users (login, pw_hash, totp_secret, role, created) VALUES (?,?,?,?,?)",
                (login, pw_hash, enc_secret, role, config.now()),
            )
            append(conn, "user_created", login, None, {"role": role})
            conn.execute("COMMIT")
        except sqlite3.IntegrityError:
            conn.execute("ROLLBACK")
            raise UserExistsError("Użytkownik już istnieje.", code="user_exists") from None
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    return secret


def authenticate(login: str, password: str, totp_code: str) -> Session:
    """Hasło + TOTP. Każdy błąd daje identyczny AuthenticationError (bez ujawniania przyczyny).

    Całość w jednej transakcji BEGIN IMMEDIATE: równoległe próby nie omijają blokady konta
    ani ochrony przed ponownym użyciem tego samego kroku TOTP."""
    now = config.now()
    login_s = login if isinstance(login, str) and _LOGIN.fullmatch(login) else ""
    pw = _prep_password(password)
    code = _code_bytes(totp_code)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            session = _authenticate_locked(conn, login_s, pw, code, now)
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    if session is None:
        raise AuthenticationError(_GENERIC)
    return session


def _authenticate_locked(
    conn: sqlite3.Connection, login: str, pw: bytes | None, code: bytes | None, now: float
) -> Session | None:
    row = conn.execute(
        "SELECT pw_hash, totp_secret, role, failed, locked_until, last_totp_step, lock_level"
        " FROM users WHERE login=?",
        (login,),
    ).fetchone()

    if row is None:  # ta sama praca co dla istniejącego konta (czas nie zdradza istnienia)
        _verify_password(pw if pw is not None else b"", _dummy_hash())
        _match_totp(_DUMMY_SECRET, code, now)
        append(conn, "login_failed", login, None, {"reason": "invalid"})
        return None

    pw_hash, enc_secret, role, failed, locked_until, last_step, level = row
    # Hasło i TOTP liczone zawsze, także przy blokadzie (czas nie zdradza stanu konta).
    pw_ok = pw is not None and _verify_password(pw, pw_hash)
    try:
        secret = decrypt_blob(enc_secret, config.subkey("totp"), login.encode()).decode()
        steps = _match_totp(secret, code, now)
    except DecryptionError:
        steps = []
    fresh = [s for s in steps if s > last_step]
    step = max(fresh) if fresh else None

    if locked_until > now:
        append(conn, "login_locked", login, None, {})
        return None
    if not (pw_ok and step is not None):
        locked = _register_failure(conn, login, failed, level, now)
        append(conn, "login_failed", login, None, {"reason": "invalid", "locked": locked})
        return None

    conn.execute(
        "UPDATE users SET failed=0, locked_until=0, lock_level=0, last_totp_step=? WHERE login=?",
        (step, login),
    )
    session = _new_session(conn, login, role, now)
    append(conn, "login_ok", login, None, {"role": role})
    return session


def authorize_restore(session: Session, job_id: str, totp_code: str) -> None:
    """Zgoda na odzyskanie oryginału (CONTRACTS v0.3 pkt c). Wymaga: ważnej sesji, roli
    `authorized` (z bazy) i kodu TOTP z NOWEGO kroku czasu (innego niż użyty przy logowaniu lub
    poprzednim restore). Zapisuje `restore` albo `restore_denied`. Nie zwraca danych.

    Kody błędów (`exc.code`): `session_invalid`, `role_denied`, `account_locked`, `totp_invalid`,
    `totp_wait_next_code` (kod z tego samego okna 30 s był już użyty: poproś o następny)."""
    if not isinstance(job_id, str):
        raise ValueError("job_id: 'job_' + 12 znaków hex.")
    check_job_id(job_id)
    now = config.now()
    code = _code_bytes(totp_code)
    token = getattr(session, "token", None)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            err = _authorize_restore_locked(conn, token, job_id, code, now)
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    if err is not None:
        raise err


def _authorize_restore_locked(
    conn: sqlite3.Connection, token: object, job_id: str, code: bytes | None, now: float
) -> Exception | None:
    sess = _load_session(conn, token, now)
    if sess is None:  # login z obiektu sesji jest niezaufany, więc nie trafia do logu
        append(conn, "restore_denied", "system", job_id, {"reason": "session"})
        return AuthorizationError("Nieprawidłowa lub wygasła sesja.", code="session_invalid")
    if sess.role != "authorized":
        append(conn, "restore_denied", sess.login, job_id, {"reason": "role"})
        return AuthorizationError("Brak uprawnień do odzyskiwania oryginałów.", code="role_denied")

    enc_secret, failed, locked_until, last_step, level = conn.execute(
        "SELECT totp_secret, failed, locked_until, last_totp_step, lock_level"
        " FROM users WHERE login=?",
        (sess.login,),
    ).fetchone()
    if locked_until > now:
        append(conn, "restore_denied", sess.login, job_id, {"reason": "locked"})
        return AuthenticationError("Konto jest czasowo zablokowane.", code="account_locked")

    try:
        secret = decrypt_blob(enc_secret, config.subkey("totp"), sess.login.encode()).decode()
        steps = _match_totp(secret, code, now)
    except DecryptionError:
        steps = []
    fresh = [s for s in steps if s > last_step]

    if steps and not fresh:  # poprawny kod, ale z już zużytego kroku: nie karzemy blokadą
        append(conn, "restore_denied", sess.login, job_id, {"reason": "totp_reused"})
        return AuthenticationError(
            "Ten kod został już użyty. Poczekaj na następny kod z aplikacji.",
            code=RESTORE_WAIT_CODE,
        )
    if not fresh:
        locked = _register_failure(conn, sess.login, failed, level, now)
        append(
            conn, "restore_denied", sess.login, job_id, {"reason": "totp_invalid", "locked": locked}
        )
        return AuthenticationError("Nieprawidłowy kod 2FA.", code="totp_invalid")

    conn.execute(
        "UPDATE users SET failed=0, last_totp_step=? WHERE login=?", (max(fresh), sess.login)
    )
    append(conn, "restore", sess.login, job_id, {})
    return None
