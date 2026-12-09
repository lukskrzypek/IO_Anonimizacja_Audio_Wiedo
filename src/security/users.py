"""Użytkownicy: hasło (scrypt + sól) + TOTP, blokada po błędach, podpisane sesje."""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
from dataclasses import dataclass

import pyotp

from . import config
from .audit import audit
from .crypto import decrypt_blob, encrypt_blob
from .db import connect
from .errors import AuthenticationError, AuthorizationError, DecryptionError, UserExistsError

ROLES = ("editor", "authorized")
MIN_PASSWORD_LEN = 10
MAX_FAILED = 5
LOCK_SECONDS = 300
SESSION_TTL = 8 * 3600
TOTP_INTERVAL = 30
_LOGIN = re.compile(r"^[A-Za-z0-9_.\-]{3,64}$")
_PW_N, _PW_R, _PW_P = 2**15, 8, 1


@dataclass(frozen=True)
class Session:
    login: str
    role: str
    issued_at: float
    token: str  # HMAC(login, rola, czas) - chroni przed ręcznym sfałszowaniem sesji


# --- hasła -------------------------------------------------------------------------------------
def _hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    h = hashlib.scrypt(
        password.encode(), salt=salt, n=_PW_N, r=_PW_R, p=_PW_P, maxmem=128 * 1024 * 1024, dklen=32
    )
    b64 = base64.b64encode
    return f"scrypt${_PW_N}${_PW_R}${_PW_P}${b64(salt).decode()}${b64(h).decode()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt_b64, hash_b64 = stored.split("$")
        salt, expected = base64.b64decode(salt_b64), base64.b64decode(hash_b64)
        h = hashlib.scrypt(
            password.encode(), salt=salt, n=int(n), r=int(r), p=int(p),
            maxmem=128 * 1024 * 1024, dklen=len(expected),
        )  # fmt: skip
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(h, expected)


# --- sesje -------------------------------------------------------------------------------------
def _token(login: str, role: str, issued_at: float) -> str:
    msg = f"{login}\x00{role}\x00{issued_at!r}".encode()
    return hmac.new(config.subkey("session"), msg, hashlib.sha256).hexdigest()


def verify_session(session: Session) -> None:
    ok = isinstance(session, Session) and hmac.compare_digest(
        session.token, _token(session.login, session.role, session.issued_at)
    )
    if not ok or config.now() - session.issued_at > SESSION_TTL:
        raise AuthorizationError("Nieprawidłowa lub wygasła sesja.")


# --- TOTP --------------------------------------------------------------------------------------
def _match_totp(secret: str, code: str, now: float, last_step: int) -> int | None:
    """Zwraca numer kroku czasowego pasującego kodu (okno ±1 krok) lub None.
    Kod z kroku <= ostatnio zużytego jest odrzucany (ochrona przed powtórzeniem)."""
    code = (code or "").strip()
    totp = pyotp.TOTP(secret, interval=TOTP_INTERVAL)
    found: int | None = None
    for off in (-1, 0, 1):  # bez wcześniejszego wyjścia: stały czas
        t = now + off * TOTP_INTERVAL
        step = int(t // TOTP_INTERVAL)
        if hmac.compare_digest(totp.at(t), code) and step > last_step:
            found = step if found is None else max(found, step)
    return found


# --- API ---------------------------------------------------------------------------------------
def create_user(login: str, password: str, role: str) -> str:
    """Tworzy użytkownika; zwraca sekret TOTP (base32) do zakodowania w QR."""
    if not _LOGIN.match(login):
        raise ValueError("Login: 3-64 znaków [A-Za-z0-9_.-].")
    if role not in ROLES:
        raise ValueError(f"Rola musi być jedną z: {ROLES}.")
    if len(password) < MIN_PASSWORD_LEN:
        raise ValueError(f"Hasło musi mieć co najmniej {MIN_PASSWORD_LEN} znaków.")

    secret = pyotp.random_base32()
    enc_secret = encrypt_blob(secret.encode(), config.subkey("totp"), login.encode())
    pw_hash = _hash_password(password)
    with connect() as conn:
        try:
            conn.execute(
                "INSERT INTO users (login, pw_hash, totp_secret, role, created) VALUES (?,?,?,?,?)",
                (login, pw_hash, enc_secret, role, config.now()),
            )
        except Exception as exc:
            if "UNIQUE" in str(exc) or "PRIMARY" in str(exc):
                raise UserExistsError("Użytkownik już istnieje.") from None
            raise
    audit("user_created", login, None, {"role": role})
    return secret


def authenticate(login: str, password: str, totp_code: str) -> Session:
    """Hasło + TOTP. Każdy błąd daje identyczny AuthenticationError (bez ujawniania przyczyny)."""
    now = config.now()
    with connect() as conn:
        row = conn.execute(
            "SELECT pw_hash, totp_secret, role, failed, locked_until, last_totp_step"
            " FROM users WHERE login=?",
            (login,),
        ).fetchone()

        if row is None:
            _verify_password(password, _DUMMY_HASH())  # wyrównanie czasu odpowiedzi
            audit("login_failed", login, None, {"reason": "invalid"})
            raise AuthenticationError("Nieprawidłowe dane logowania.")

        pw_hash, enc_secret, role, failed, locked_until, last_step = row
        if locked_until > now:
            audit("login_locked", login, None, {})
            raise AuthenticationError("Nieprawidłowe dane logowania.")

        pw_ok = _verify_password(password, pw_hash)
        try:
            secret = decrypt_blob(enc_secret, config.subkey("totp"), login.encode()).decode()
            step = _match_totp(secret, totp_code, now, last_step)
        except DecryptionError:
            step = None

        if not (pw_ok and step is not None):
            failed += 1
            lock = now + LOCK_SECONDS if failed >= MAX_FAILED else 0
            conn.execute(
                "UPDATE users SET failed=?, locked_until=? WHERE login=?",
                (0 if lock else failed, lock, login),
            )
            audit("login_failed", login, None, {"reason": "invalid", "locked": bool(lock)})
            raise AuthenticationError("Nieprawidłowe dane logowania.")

        conn.execute(
            "UPDATE users SET failed=0, locked_until=0, last_totp_step=? WHERE login=?",
            (step, login),
        )
    audit("login_ok", login, None, {"role": role})
    return Session(login, role, now, _token(login, role, now))


_dummy: str | None = None


def _DUMMY_HASH() -> str:  # noqa: N802
    global _dummy
    if _dummy is None:
        _dummy = _hash_password("dummy-password-for-timing")
    return _dummy
