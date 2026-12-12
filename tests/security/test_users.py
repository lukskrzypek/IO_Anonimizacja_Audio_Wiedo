import sqlite3

import pyotp
import pytest

import security
from security import AuthenticationError, UserExistsError, authenticate, create_user
from security import users as users_mod

PW = "silne-haslo"


def code(secret, t=None):
    return pyotp.TOTP(secret).at(t) if t else pyotp.TOTP(secret).now()


def test_create_and_login(clock):
    s = create_user("redaktor1", PW, "editor")
    sess = authenticate("redaktor1", PW, code(s, clock["t"]))
    assert sess.role == "editor" and sess.login == "redaktor1"


def test_wrong_password(clock):
    s = create_user("redaktor1", PW, "editor")
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", "zle-haslo-123", code(s, clock["t"]))


def test_wrong_totp(clock):
    create_user("redaktor1", PW, "editor")
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", PW, "000000")


def test_expired_totp(clock):
    s = create_user("redaktor1", PW, "editor")
    old = code(s, clock["t"])
    clock["t"] += 120
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", PW, old)


def test_totp_clock_skew_one_step_ok(clock):
    s = create_user("redaktor1", PW, "editor")
    prev = code(s, clock["t"] - 30)
    assert authenticate("redaktor1", PW, prev)


def test_totp_replay_rejected(clock):
    s = create_user("redaktor1", PW, "editor")
    c = code(s, clock["t"])
    authenticate("redaktor1", PW, c)
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", PW, c)


def test_unknown_user_same_error(clock):
    with pytest.raises(AuthenticationError, match="Nieprawidłowe dane logowania"):
        authenticate("nikt", PW, "123456")


def test_lockout_after_failures(clock):
    s = create_user("redaktor1", PW, "editor")
    for _ in range(users_mod.MAX_FAILED):
        with pytest.raises(AuthenticationError):
            authenticate("redaktor1", "zle-haslo-123", "000000")
    with pytest.raises(AuthenticationError):  # nawet poprawne dane są blokowane
        authenticate("redaktor1", PW, code(s, clock["t"]))
    clock["t"] += users_mod.LOCK_SECONDS + 31
    assert authenticate("redaktor1", PW, code(s, clock["t"]))


def test_duplicate_invalid_role_weak_password():
    create_user("redaktor1", PW, "editor")
    with pytest.raises(UserExistsError):
        create_user("redaktor1", PW, "editor")
    with pytest.raises(ValueError):
        create_user("ktos", PW, "admin")
    with pytest.raises(ValueError):
        create_user("ktos", "krotkie", "editor")
    with pytest.raises(ValueError):
        create_user("zły login!", PW, "editor")


def test_no_plaintext_password_or_secret_on_disk(sec):
    s = create_user("redaktor1", PW, "editor")
    raw = b"".join(p.read_bytes() for p in sec.iterdir() if p.is_file())
    assert PW.encode() not in raw and s.encode() not in raw
    row = sqlite3.connect(sec / "security.db").execute("SELECT pw_hash FROM users").fetchone()
    assert row[0].startswith("scrypt$")


def test_session_expires(clock):
    s = create_user("a-user", PW, "authorized")
    sess = authenticate("a-user", PW, code(s, clock["t"]))
    clock["t"] += users_mod.SESSION_TTL + 1
    with pytest.raises(security.AuthorizationError):
        security.get_session(sess.token)
