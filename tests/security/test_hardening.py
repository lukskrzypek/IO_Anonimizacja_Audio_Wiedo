"""Etap B: czas odpowiedzi, blokada wykładnicza, zapis atomowy, hasło, perf."""

import logging
import os
import sqlite3
import sys
import unicodedata

import pyotp
import pytest

import security
from security import (
    AuthenticationError,
    UserExistsError,
    authenticate,
    create_user,
    crypto,
    read_audit,
    verify_audit_chain,
)
from security import config as config_mod
from security import users as users_mod

PW = "silne-haslo"


def totp(secret, t):
    return pyotp.TOTP(secret).at(t)


@pytest.fixture
def scrypt_calls(monkeypatch):
    """Liczy wywołania scrypt w users (deterministyczny zamiennik pomiaru czasu)."""
    calls: list[str] = []
    real = users_mod.scrypt_raw

    def spy(secret, salt, n, r, p, dklen, op):
        calls.append(op)
        return real(secret, salt, n, r, p, dklen, op)

    monkeypatch.setattr(users_mod, "scrypt_raw", spy)
    users_mod._dummy_hash()  # rozgrzewka: atrapa policzona raz, przed pomiarem
    calls.clear()
    return calls


# --- 8: czas odpowiedzi i blokada ----------------------------------------------------------------
def test_unknown_login_costs_same_scrypt_as_wrong_password(clock, scrypt_calls):
    create_user("redaktor1", PW)
    scrypt_calls.clear()
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", "zle-haslo-123", "000000")
    known = list(scrypt_calls)
    scrypt_calls.clear()
    with pytest.raises(AuthenticationError):
        authenticate("nie-ma-takiego", "zle-haslo-123", "000000")
    assert scrypt_calls == known == ["password_verify"]


def test_locked_account_still_does_password_work(clock, scrypt_calls):
    create_user("redaktor1", PW)
    for _ in range(users_mod.MAX_FAILED):
        with pytest.raises(AuthenticationError):
            authenticate("redaktor1", "zle-haslo-123", "000000")
    scrypt_calls.clear()
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", PW, "000000")
    assert scrypt_calls == ["password_verify"]  # blokada nie skraca czasu odpowiedzi


def test_malformed_password_input_still_costs_a_scrypt(clock, scrypt_calls):
    create_user("redaktor1", PW)
    scrypt_calls.clear()
    for bad in (None, "x" * (users_mod.MAX_PASSWORD_LEN + 1)):
        with pytest.raises(AuthenticationError):
            authenticate("nikt", bad, "000000")  # type: ignore[arg-type]
    assert scrypt_calls == ["password_verify"] * 2


def _fail_until_locked(login):
    for _ in range(users_mod.MAX_FAILED):
        with pytest.raises(AuthenticationError):
            authenticate(login, "zle-haslo-123", "000000")


def _locked_until(sec, login):
    return (
        sqlite3.connect(sec / "security.db")
        .execute("SELECT locked_until FROM users WHERE login=?", (login,))
        .fetchone()[0]
    )


def test_lockout_grows_exponentially_and_is_capped(sec, clock):
    create_user("redaktor1", PW)
    base = users_mod.LOCK_SECONDS
    durations = []
    for _ in range(3):
        _fail_until_locked("redaktor1")
        durations.append(_locked_until(sec, "redaktor1") - clock["t"])
        clock["t"] += durations[-1] + 1
    assert durations == [base, 2 * base, 4 * base]
    assert users_mod._lock_duration(0) == base
    assert users_mod._lock_duration(10_000) == users_mod.MAX_LOCK_SECONDS  # nigdy na stałe


def test_lock_expires_and_success_resets_level(sec, clock):
    s = create_user("redaktor1", PW)
    _fail_until_locked("redaktor1")
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", PW, totp(s, clock["t"]))
    clock["t"] += users_mod.LOCK_SECONDS + 31
    assert authenticate("redaktor1", PW, totp(s, clock["t"]))
    lvl = sqlite3.connect(sec / "security.db").execute("SELECT lock_level FROM users").fetchone()
    assert lvl[0] == 0
    _fail_until_locked("redaktor1")  # po sukcesie znów zaczyna od najkrótszej blokady
    assert _locked_until(sec, "redaktor1") - clock["t"] == users_mod.LOCK_SECONDS


def test_attempts_during_lock_do_not_extend_it(sec, clock):
    create_user("redaktor1", PW)
    _fail_until_locked("redaktor1")
    until = _locked_until(sec, "redaktor1")
    for _ in range(20):
        with pytest.raises(AuthenticationError):
            authenticate("redaktor1", "zle-haslo-123", "000000")
    assert _locked_until(sec, "redaktor1") == until  # nie da się przedłużać blokady bez końca


# --- 9: zapis atomowy ----------------------------------------------------------------------------
def test_master_files_written_without_temp_leftovers(sec):
    names = sorted(p.name for p in sec.iterdir())
    assert "master.salt" in names and "master.check" in names
    assert not [n for n in names if n.endswith(".tmp")]


def test_atomic_write_failure_keeps_old_file_and_cleans_tmp(tmp_path, monkeypatch):
    (tmp_path / "wlasny").mkdir()
    tmp_path = tmp_path / "wlasny"  # autouse `sec` zajmuje tmp_path/data
    target = tmp_path / "f.bin"
    config_mod.atomic_write_bytes(target, b"stare")

    def boom(src, dst):
        raise OSError("symulowana awaria")

    monkeypatch.setattr(config_mod.os, "replace", boom)
    with pytest.raises(OSError):
        config_mod.atomic_write_bytes(target, b"nowe")
    assert target.read_bytes() == b"stare"
    assert [p.name for p in tmp_path.iterdir()] == ["f.bin"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows: brak bitów uprawnień POSIX")
def test_master_files_have_restrictive_permissions(sec):
    for name in ("master.salt", "master.check", "audit.anchor"):
        security.audit("e", "u", None, {})
        assert (sec / name).stat().st_mode & 0o777 == 0o600


def test_reconfigure_with_existing_files_works_and_wrong_pass_still_fails(sec):
    security.reset()
    security.configure(sec, "haslo-glowne-testowe")
    security.reset()
    with pytest.raises(security.ConfigError):
        security.configure(sec, "inne-haslo")


# --- 10: hasło, IntegrityError, porządki ---------------------------------------------------------
def test_password_nfc_normalization(clock):
    composed = "zażółć-gęślą-jaźń"
    decomposed = unicodedata.normalize("NFD", composed)
    assert composed != decomposed
    s = create_user("redaktor1", composed)
    assert authenticate("redaktor1", decomposed, totp(s, clock["t"]))  # ta sama forma NFC


def test_password_length_limits():
    ok = "a" * users_mod.MAX_PASSWORD_LEN
    create_user("dlugie1", ok)
    with pytest.raises(ValueError):
        create_user("dlugie2", ok + "a")
    with pytest.raises(ValueError):
        create_user("krotkie1", "a" * (users_mod.MIN_PASSWORD_LEN - 1))
    with pytest.raises(ValueError):
        create_user("bytes123", b"silne-haslo")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        create_user("surr1234", "silne-haslo-\ud800")


def test_duplicate_user_is_user_exists_via_integrity_error():
    create_user("redaktor1", PW)
    with pytest.raises(UserExistsError) as exc:
        create_user("redaktor1", PW)
    assert exc.value.code == "user_exists"
    assert [e["event"] for e in read_audit()].count("user_created") == 1


def test_other_sqlite_errors_are_not_mistaken_for_duplicate(monkeypatch):
    def broken(*_a, **_k):
        raise sqlite3.OperationalError("UNIQUE w treści komunikatu, ale to nie duplikat")

    monkeypatch.setattr(users_mod, "append", broken)
    with pytest.raises(sqlite3.OperationalError):
        create_user("redaktor1", PW)
    monkeypatch.undo()
    create_user("redaktor1", PW)  # poprzednia próba została wycofana, konto nie istnieje


def test_security_sources_have_no_dynamic_import_or_message_sniffing():
    import inspect

    from security import audit as audit_mod

    for mod in (users_mod, audit_mod, crypto):
        src = inspect.getsource(mod)
        assert "__import__" not in src
    assert '"UNIQUE"' not in inspect.getsource(users_mod)
    assert "import os" not in inspect.getsource(crypto._random_nonce)


# --- 11: perf ------------------------------------------------------------------------------------
def test_scrypt_perf_log_has_time_but_no_secrets(caplog, clock):
    secret_pw = "haslo-ktore-nie-moze-wyciec"
    with caplog.at_level(logging.INFO, logger="perf"):
        create_user("redaktor1", secret_pw)
        with pytest.raises(AuthenticationError):
            authenticate("redaktor1", secret_pw, "000000")
    msgs = [r.getMessage() for r in caplog.records if r.name == "perf"]
    assert any("stage=scrypt" in m and "op=password_hash" in m and "seconds=" in m for m in msgs)
    assert any("op=password_verify" in m for m in msgs)
    assert not any(secret_pw in m or "redaktor1" in m for m in msgs)


def test_derive_key_perf_log(caplog):
    with caplog.at_level(logging.INFO, logger="perf"):
        crypto.derive_key("haslo", os.urandom(16))
    assert any("op=derive_key" in r.getMessage() for r in caplog.records)


def test_audit_still_valid_after_all_flows(clock):
    s = create_user("redaktor1", PW)
    authenticate("redaktor1", PW, totp(s, clock["t"]))
    assert verify_audit_chain()
