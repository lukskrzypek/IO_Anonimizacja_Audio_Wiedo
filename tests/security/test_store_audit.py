import sqlite3
from dataclasses import replace
from pathlib import Path

import pyotp
import pytest

import security
from security import (
    AuthorizationError,
    NotFoundError,
    audit,
    authenticate,
    authorize_restore,
    create_user,
    load_mapping,
    read_audit,
    save_mapping,
    verify_audit_chain,
)

PW = "silne-haslo"
JOB = "job_0123456789ab"


def login(clock, name, role):
    secret = create_user(name, PW, role)
    return secret, authenticate(name, PW, pyotp.TOTP(secret).at(clock["t"]))


def _totp(secret, clock):
    return pyotp.TOTP(secret).at(clock["t"])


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
    """Editor nie dostaje zgody. Bajty mapowania zostają za `load_mapping` (odczyt pipeline'u)."""
    save_mapping(JOB, "d", b"oryginal")
    secret, sess = login(clock, "redaktor1", "editor")
    clock["t"] += 30
    with pytest.raises(AuthorizationError):
        authorize_restore(sess, JOB, _totp(secret, clock))
    assert [e["event"] for e in read_audit()][-1] == "restore_denied"
    assert load_mapping(JOB, "d") == b"oryginal"


def test_recover_denied_for_forged_session(clock):
    save_mapping(JOB, "d", b"oryginal")
    secret, sess = login(clock, "redaktor1", "editor")
    clock["t"] += 30
    with pytest.raises(AuthorizationError):
        authorize_restore(replace(sess, role="authorized"), JOB, _totp(secret, clock))


def test_recover_ok_is_audited_without_content(clock):
    save_mapping(JOB, "d", b"oryginal-tajny")
    secret, sess = login(clock, "szef", "authorized")
    clock["t"] += 30
    authorize_restore(sess, JOB, _totp(secret, clock))
    assert load_mapping(JOB, "d") == b"oryginal-tajny"
    last = read_audit()[-1]
    assert last["event"] == "restore" and last["job_id"] == JOB
    assert "oryginal" not in str(last) and "szef" not in str(last)


def test_recover_missing_is_audited(clock):
    secret, sess = login(clock, "szef", "authorized")
    clock["t"] += 30
    authorize_restore(sess, JOB, _totp(secret, clock))
    with pytest.raises(NotFoundError):
        load_mapping(JOB, "brak")
    assert read_audit()[-1]["event"] == "restore"


def test_audit_append_only(sec):
    audit("test", "u1", None, {})
    con = sqlite3.connect(sec / "security.db")
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("UPDATE audit SET event='x'")
    with pytest.raises(sqlite3.DatabaseError):
        con.execute("DELETE FROM audit")


def test_audit_chain_detects_tampering(sec):
    for i in range(3):
        audit("e", "u1", JOB, {"i": i})
    assert verify_audit_chain()
    con = sqlite3.connect(sec / "security.db")
    con.execute("DROP TRIGGER audit_no_update")
    con.execute("UPDATE audit SET event='zmieniony' WHERE id=2")
    con.commit()
    assert not verify_audit_chain()


def test_audit_sanitizes_pii():
    audit("e", "jan.kowalski", JOB, {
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


def test_recover_original_absent_outside_tests():
    """Odzyskiwanie nie jest w publicznym API; poza testami nikt tej nazwy nie woła."""
    assert "recover_original" not in security.__all__
    assert not hasattr(security, "recover_original")
    root = Path(__file__).resolve().parents[2]
    hits = []
    for folder in ("src", "scripts"):
        for path in (root / folder).rglob("*"):
            if "__pycache__" in path.parts or path.suffix not in {".py", ".md"}:
                continue
            if "recover_original" in path.read_text(encoding="utf-8"):
                hits.append(path.relative_to(root).as_posix())
    assert hits == []
