"""Etap A: sesje, authorize_restore, wejście TOTP, kontrakt create_user, łańcuch audytu."""

import json
import sqlite3
from dataclasses import replace

import pyotp
import pytest

import security
from security import (
    AuthenticationError,
    AuthorizationError,
    audit,
    authenticate,
    authorize_restore,
    create_user,
    get_session,
    logout,
    read_audit,
    verify_audit_chain,
)
from security import users as users_mod

PW = "silne-haslo"
JOB = "job_0123456789ab"


def totp(secret, t):
    return pyotp.TOTP(secret).at(t)


def login(clock, name, role="editor"):
    secret = create_user(name, PW, role)
    return secret, authenticate(name, PW, totp(secret, clock["t"]))


def events():
    return [e["event"] for e in read_audit()]


def db(sec):
    return sqlite3.connect(sec / "security.db", timeout=10)


# --- create_user (kontrakt v0.3 pkt a) -----------------------------------------------------------
def test_create_user_defaults_to_editor(clock):
    s = create_user("redaktor1", PW)  # dokładnie 2 argumenty, jak w kontrakcie
    assert authenticate("redaktor1", PW, totp(s, clock["t"])).role == "editor"


@pytest.mark.parametrize("role", ["admin", "", "AUTHORIZED", "editor ", None, 1, ["authorized"]])
def test_create_user_rejects_bad_role(role):
    with pytest.raises(ValueError):
        create_user("ktos1", PW, role)  # type: ignore[arg-type]


def test_create_user_login_newline_rejected():
    with pytest.raises(ValueError):
        create_user("ktos1\n", PW)


# --- get_session / logout (pkt b) ----------------------------------------------------------------
def test_get_session_returns_same_identity(clock):
    _, sess = login(clock, "redaktor1")
    got = get_session(sess.token)
    assert (got.login, got.role, got.token) == ("redaktor1", "editor", sess.token)
    assert got.expires == pytest.approx(clock["t"] + users_mod.SESSION_TTL)


def test_tokens_are_random_and_not_stored_plain(sec, clock):
    secret, a = login(clock, "redaktor1")
    clock["t"] += 31
    b = authenticate("redaktor1", PW, totp(secret, clock["t"]))
    assert a.token != b.token and len(a.token) == 64
    raw = db(sec).execute("SELECT token_hash FROM sessions").fetchall()
    assert a.token not in str(raw) and b.token not in str(raw)


def test_logout_invalidates_session(clock):
    _, sess = login(clock, "redaktor1")
    logout(sess.token)
    with pytest.raises(AuthorizationError):
        get_session(sess.token)
    logout(sess.token)  # idempotentne
    assert events().count("logout") == 1


def test_session_expires(clock):
    _, sess = login(clock, "redaktor1")
    clock["t"] += users_mod.SESSION_TTL + 1
    with pytest.raises(AuthorizationError) as exc:
        get_session(sess.token)
    assert exc.value.code == "session_invalid"


@pytest.mark.parametrize(
    "token", ["", "x" * 64, "a" * 64, "zażółć", "ł" * 64, "A" * 64, None, 5, b"ab"]
)
def test_get_session_garbage_token(clock, token):
    login(clock, "redaktor1")
    with pytest.raises(AuthorizationError):
        get_session(token)  # type: ignore[arg-type]
    logout(token)  # type: ignore[arg-type]  # bez wyjątku


def test_role_change_in_db_applies_immediately(sec, clock):
    _, sess = login(clock, "redaktor1", "editor")
    c = db(sec)
    c.execute("UPDATE users SET role='authorized' WHERE login='redaktor1'")
    c.commit()
    assert get_session(sess.token).role == "authorized"
    c.execute("UPDATE users SET role='editor' WHERE login='redaktor1'")
    c.commit()
    assert get_session(sess.token).role == "editor"


def test_deleted_account_kills_session(sec, clock):
    _, sess = login(clock, "redaktor1")
    c = db(sec)
    c.execute("DELETE FROM users WHERE login='redaktor1'")
    c.commit()
    with pytest.raises(AuthorizationError):
        get_session(sess.token)


def test_session_object_cannot_be_forged(clock):
    _, sess = login(clock, "redaktor1")
    assert get_session(replace(sess, role="authorized", login="szef1").token).role == "editor"
    with pytest.raises(AuthorizationError):
        get_session(sess.token[:-1] + ("0" if sess.token[-1] != "0" else "1"))


# --- authorize_restore (pkt c) -------------------------------------------------------------------
def test_restore_ok_needs_new_totp_step_and_is_audited(clock):
    secret, sess = login(clock, "szef1", "authorized")
    clock["t"] += 30
    authorize_restore(sess, JOB, totp(secret, clock["t"]))
    last = read_audit()[-1]
    assert last["event"] == "restore" and last["job_id"] == JOB
    assert "szef1" not in str(last) and verify_audit_chain()


def test_restore_same_code_as_login_rejected_with_wait_code(clock):
    secret, sess = login(clock, "szef1", "authorized")
    with pytest.raises(AuthenticationError) as exc:
        authorize_restore(sess, JOB, totp(secret, clock["t"]))  # ten sam kod i to samo okno
    assert exc.value.code == "totp_wait_next_code"
    assert read_audit()[-1]["event"] == "restore_denied"
    clock["t"] += 30  # po następnym kroku GUI może ponowić
    authorize_restore(sess, JOB, totp(secret, clock["t"]))


def test_restore_code_cannot_be_reused(clock):
    secret, sess = login(clock, "szef1", "authorized")
    clock["t"] += 30
    c = totp(secret, clock["t"])
    authorize_restore(sess, JOB, c)
    with pytest.raises(AuthenticationError) as exc:
        authorize_restore(sess, JOB, c)
    assert exc.value.code == "totp_wait_next_code"


def test_restore_reuse_does_not_count_toward_lockout(clock):
    secret, sess = login(clock, "szef1", "authorized")
    for _ in range(users_mod.MAX_FAILED + 2):
        with pytest.raises(AuthenticationError) as exc:
            authorize_restore(sess, JOB, totp(secret, clock["t"]))
        assert exc.value.code == "totp_wait_next_code"


def test_restore_denied_for_editor_is_audited(clock):
    secret, sess = login(clock, "redaktor1", "editor")
    clock["t"] += 30
    with pytest.raises(AuthorizationError) as exc:
        authorize_restore(sess, JOB, totp(secret, clock["t"]))
    assert exc.value.code == "role_denied"
    last = read_audit()[-1]
    assert last["event"] == "restore_denied" and "role" in last["details"]
    assert "restore" not in events()[:-1]


def test_restore_role_taken_from_db_not_object(clock):
    secret, sess = login(clock, "redaktor1", "editor")
    clock["t"] += 30
    with pytest.raises(AuthorizationError):
        authorize_restore(replace(sess, role="authorized"), JOB, totp(secret, clock["t"]))


def test_restore_role_demoted_after_login_is_denied(sec, clock):
    secret, sess = login(clock, "szef1", "authorized")
    c = db(sec)
    c.execute("UPDATE users SET role='editor' WHERE login='szef1'")
    c.commit()
    clock["t"] += 30
    with pytest.raises(AuthorizationError):
        authorize_restore(sess, JOB, totp(secret, clock["t"]))


def test_restore_after_logout_or_expiry_denied_and_audited(clock):
    secret, sess = login(clock, "szef1", "authorized")
    logout(sess.token)
    clock["t"] += 30
    with pytest.raises(AuthorizationError) as exc:
        authorize_restore(sess, JOB, totp(secret, clock["t"]))
    assert exc.value.code == "session_invalid"
    assert read_audit()[-1]["event"] == "restore_denied"


def test_restore_wrong_code_denied_and_counts_failures(clock):
    _, sess = login(clock, "szef1", "authorized")
    clock["t"] += 30
    for _ in range(users_mod.MAX_FAILED):
        with pytest.raises(AuthenticationError) as exc:
            authorize_restore(sess, JOB, "000000")
        assert exc.value.code in ("totp_invalid", "account_locked")
    with pytest.raises(AuthenticationError) as exc:
        authorize_restore(sess, JOB, "000000")
    assert exc.value.code == "account_locked"
    assert "restore" not in events()


@pytest.mark.parametrize(
    "bad", ["", "12345", "1234567", "12345ł", "١٢٣٤٥٦", " 123456", "123456\n", None, 123456, b"1"]
)
def test_restore_malformed_code_is_authentication_error(clock, bad):
    _, sess = login(clock, "szef1", "authorized")
    clock["t"] += 30
    with pytest.raises(AuthenticationError):
        authorize_restore(sess, JOB, bad)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "job", ["job1", "", "../x", "job_ZZZZZZZZZZZZ", "job_0123456789abc", None, 5]
)
def test_restore_invalid_job_id_rejected(clock, job):
    secret, sess = login(clock, "szef1", "authorized")
    clock["t"] += 30
    with pytest.raises(ValueError):
        authorize_restore(sess, job, totp(secret, clock["t"]))  # type: ignore[arg-type]
    assert "restore" not in events()


def test_restore_garbage_session_object(clock):
    with pytest.raises(AuthorizationError):
        authorize_restore(None, JOB, "123456")  # type: ignore[arg-type]
    with pytest.raises(AuthorizationError):
        authorize_restore(security.Session("x", "a", "authorized", 9e12), JOB, "123456")


def test_recover_original_uses_db_role(sec, clock):
    """Rola z bazy, nie z obiektu sesji. Po zgodzie bajty idą z `load_mapping`."""
    security.save_mapping(JOB, "d", b"tajne")
    secret, sess = login(clock, "redaktor1", "editor")
    c = db(sec)
    c.execute("UPDATE users SET role='authorized' WHERE login='redaktor1'")
    c.commit()
    clock["t"] += 30
    authorize_restore(sess, JOB, totp(secret, clock["t"]))
    assert security.load_mapping(JOB, "d") == b"tajne"
    logout(sess.token)
    clock["t"] += 30
    with pytest.raises(AuthorizationError):
        authorize_restore(sess, JOB, totp(secret, clock["t"]))


# --- TOTP: wejście (pkt 4) -----------------------------------------------------------------------
BAD_CODES = [
    "12345ł", "١٢٣٤٥٦", "１２３４５６", "12345", "1234567", "", " 123456", "123456 ",
    "123456\n", "12 345", "abcdef", "\x00" * 6, "😀😀😀😀😀😀", None, 123456, b"123456", ["1"],
]  # fmt: skip


@pytest.mark.parametrize("bad", BAD_CODES)
def test_authenticate_bad_code_is_authentication_error_never_typeerror(clock, bad):
    create_user("redaktor1", PW)
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", PW, bad)  # type: ignore[arg-type]


def test_valid_code_with_whitespace_not_accepted(clock):
    s = create_user("redaktor1", PW)
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", PW, " " + totp(s, clock["t"]))


@pytest.mark.parametrize("bad", [None, 5, b"x", "ł" * 20, "a" * 100_000, "\ud800", "a\nb"])
def test_authenticate_odd_login_or_password_types(clock, bad):
    create_user("redaktor1", PW)
    with pytest.raises(AuthenticationError):
        authenticate(bad, PW, "123456")  # type: ignore[arg-type]
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", bad, "123456")  # type: ignore[arg-type]


# --- łańcuch audytu (pkt 6) ----------------------------------------------------------------------
def _fill(n=3):
    for i in range(n):
        audit("e", "u1", JOB, {"i": i})


def _drop_triggers(sec):
    c = db(sec)
    c.execute("DROP TRIGGER audit_no_update")
    c.execute("DROP TRIGGER audit_no_delete")
    return c


def test_audit_ok_and_job_id_validation():
    _fill()
    assert verify_audit_chain()
    for bad in ("job1", "../x", "job_xyz", "", 5):
        with pytest.raises(ValueError):
            audit("e", "u1", bad, {})  # type: ignore[arg-type]
    audit("e", "u1", None, {})
    assert verify_audit_chain()


def test_audit_modification_detected(sec):
    _fill()
    c = _drop_triggers(sec)
    c.execute("UPDATE audit SET event='zmieniony' WHERE id=2")
    c.commit()
    assert not verify_audit_chain()


def test_audit_truncation_detected(sec):
    _fill(4)
    c = _drop_triggers(sec)
    c.execute("DELETE FROM audit WHERE id=4")  # obcięty koniec: reszta łańcucha nadal spójna
    c.commit()
    assert not verify_audit_chain()


def test_audit_truncation_of_all_entries_detected(sec):
    _fill(2)
    c = _drop_triggers(sec)
    c.execute("DELETE FROM audit")
    c.commit()
    assert not verify_audit_chain()


def test_audit_anchor_missing_or_tampered_detected(sec):
    _fill()
    anchor = sec / "audit.anchor"
    good = anchor.read_bytes()
    anchor.unlink()
    assert not verify_audit_chain()
    doc = json.loads(good)
    doc["count"] -= 1  # cofnięcie kotwicy, by ukryć obcięcie
    anchor.write_text(json.dumps(doc))
    assert not verify_audit_chain()
    anchor.write_bytes(b"{nie json")
    assert not verify_audit_chain()
    anchor.write_bytes(b"[]")
    assert not verify_audit_chain()
    anchor.write_bytes(good)
    assert verify_audit_chain()


def test_audit_chain_not_recomputable_with_plain_sha256(sec):
    """Atakujący z dostępem do pliku, ale bez klucza, nie przeliczy łańcucha zwykłym SHA-256."""
    import hashlib

    _fill(3)
    c = _drop_triggers(sec)
    rows = c.execute("SELECT id, ts, event, user_ref, job_id, details FROM audit").fetchall()
    prev = "0" * 64
    for id_, ts, ev, uref, job, det in rows:
        ev = "podmieniony" if id_ == 2 else ev
        payload = json.dumps([prev, ts, ev, uref, job, det], separators=(",", ":"))
        h = hashlib.sha256(payload.encode()).hexdigest()
        c.execute("UPDATE audit SET event=?, prev_hash=?, hash=? WHERE id=?", (ev, prev, h, id_))
        prev = h
    c.commit()
    assert not verify_audit_chain()
