import sqlite3
from dataclasses import replace

import pyotp
import pytest

import security
from security import (
    AuthorizationError,
    NotFoundError,
    audit,
    authenticate,
    create_user,
    load_mapping,
    read_audit,
    recover_original,
    save_mapping,
    verify_audit_chain,
)

PW = "silne-haslo"


def login(clock, name, role):
    s = create_user(name, PW, role)
    return authenticate(name, PW, pyotp.TOTP(s).at(clock["t"]))


def test_mapping_roundtrip_and_encrypted_at_rest(sec):
    save_mapping("job1", "det1", b"Jan Kowalski WX12345")
    assert load_mapping("job1", "det1") == b"Jan Kowalski WX12345"
    raw = sqlite3.connect(sec / "security.db").execute("SELECT blob FROM mappings").fetchone()[0]
    assert b"Kowalski" not in raw


def test_mapping_missing_and_overwrite():
    with pytest.raises(NotFoundError):
        load_mapping("job1", "nope")
    save_mapping("job1", "d", b"1")
    save_mapping("job1", "d", b"2")
    assert load_mapping("job1", "d") == b"2"


def test_mapping_swap_detected(sec):
    save_mapping("job1", "a", b"AAA")
    save_mapping("job1", "b", b"BBB")
    con = sqlite3.connect(sec / "security.db")
    blob_a = con.execute("SELECT blob FROM mappings WHERE det_id='a'").fetchone()[0]
    con.execute("UPDATE mappings SET blob=? WHERE det_id='b'", (blob_a,))
    con.commit()
    with pytest.raises(security.DecryptionError):
        load_mapping("job1", "b")


def test_invalid_ids():
    with pytest.raises(ValueError):
        save_mapping("../x", "d", b"1")


def test_recover_denied_for_editor(clock):
    save_mapping("job1", "d", b"oryginal")
    sess = login(clock, "redaktor1", "editor")
    with pytest.raises(AuthorizationError):
        recover_original(sess, "job1", "d")
    assert [e["event"] for e in read_audit()][-1] == "recover_denied"


def test_recover_denied_for_forged_session(clock):
    save_mapping("job1", "d", b"oryginal")
    sess = login(clock, "redaktor1", "editor")
    with pytest.raises(AuthorizationError):
        recover_original(replace(sess, role="authorized"), "job1", "d")


def test_recover_ok_is_audited_without_content(clock):
    save_mapping("job1", "d", b"oryginal-tajny")
    sess = login(clock, "szef", "authorized")
    assert recover_original(sess, "job1", "d") == b"oryginal-tajny"
    last = read_audit()[-1]
    assert last["event"] == "recover" and last["job_id"] == "job1"
    assert "oryginal" not in str(last) and "szef" not in str(last)


def test_recover_missing_is_audited(clock):
    sess = login(clock, "szef", "authorized")
    with pytest.raises(NotFoundError):
        recover_original(sess, "job1", "brak")
    assert read_audit()[-1]["event"] == "recover_failed"


def test_audit_append_only(sec):
    audit("test", "u1", None, {})
    con = sqlite3.connect(sec / "security.db")
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("UPDATE audit SET event='x'")
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("DELETE FROM audit")


def test_audit_chain_detects_tampering(sec):
    for i in range(3):
        audit("e", "u1", "job", {"i": i})
    assert verify_audit_chain()
    con = sqlite3.connect(sec / "security.db")
    con.execute("DROP TRIGGER audit_no_update")
    con.execute("UPDATE audit SET event='zmieniony' WHERE id=2")
    con.commit()
    assert not verify_audit_chain()


def test_audit_sanitizes_pii():
    audit("e", "jan.kowalski", "job", {
        "name": "Jan Kowalski", "plate": "WX12345", "note": "Jan Kowalski mieszka tu", "n": 3,
    })  # fmt: skip
    e = read_audit()[-1]
    assert "kowalski" not in str(e).lower() and "WX12345" not in str(e)
    assert '"n":3' in e["details"] and "_dropped_fields" in e["details"]


def test_wrong_master_passphrase(sec):
    security.reset()
    with pytest.raises(security.ConfigError):
        security.configure(sec, "zle-haslo-glowne")


def test_unconfigured():
    security.reset()
    with pytest.raises(security.ConfigError):
        save_mapping("j", "d", b"x")
