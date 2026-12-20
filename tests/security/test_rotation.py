"""Rotacja hasła głównego: poprawność, brak zmian przy błędach, współbieżność."""

from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import threading
import unicodedata
from pathlib import Path

import pyotp
import pytest

import security
from security import (
    AuthenticationError,
    AuthorizationError,
    ConfigError,
    DecryptionError,
    SecurityError,
    authenticate,
    configure,
    create_user,
    get_session,
    load_mapping,
    read_audit,
    recovery,
    reset,
    rotate_master_key,
    rotation,
    save_mapping,
    verify_audit_chain,
)

OLD = "haslo-glowne-testowe"
NEW = "nowe-haslo-glowne-2"
PW = "silne-haslo"
NEEDED_FREE_BYTES = 600 * 1024 * 1024
CLEAN_NAMES = {"security.db", "audit.anchor", "master.salt", "master.check", "rotation.lock"}


def snapshot(directory: Path) -> dict[str, bytes | None]:
    return {p.name: (p.read_bytes() if p.is_file() else None) for p in directory.iterdir()}


def seed(n: int = 5) -> dict[tuple[str, str], bytes]:
    data = {}
    for i in range(n):
        key = (f"job_{i:012x}", f"det{i}")
        data[key] = f"tajna-wartosc-{i}".encode() * (i + 1)
        save_mapping(*key, data[key])
    return data


def assert_all_readable(data: dict[tuple[str, str], bytes]) -> None:
    for (job_id, det_id), blob in data.items():
        assert load_mapping(job_id, det_id) == blob


def reopen(directory: Path, passphrase: str) -> None:
    reset()
    configure(directory, passphrase)


def test_rotation_moves_everything_to_the_new_key(sec, clock):
    data = seed()
    secret = create_user("redaktor1", PW)
    session = authenticate("redaktor1", PW, pyotp.TOTP(secret).at(clock["t"]))
    salt_before = (sec / "master.salt").read_bytes()
    blobs_before = snapshot(sec)["security.db"]

    rotate_master_key(OLD, NEW)

    assert_all_readable(data)
    assert (sec / "master.salt").read_bytes() != salt_before
    assert snapshot(sec)["security.db"] != blobs_before
    assert set(snapshot(sec)) == CLEAN_NAMES
    with pytest.raises(AuthorizationError):  # sesje unieważnione
        get_session(session.token)
    clock["t"] += 90
    again = authenticate("redaktor1", PW, pyotp.TOTP(secret).at(clock["t"]))  # TOTP przeżył
    assert again.login == "redaktor1"
    assert verify_audit_chain()
    events = [r["event"] for r in read_audit()]
    assert "master_rotated" in events

    reopen(sec, NEW)
    assert_all_readable(data)
    assert verify_audit_chain()
    reset()
    with pytest.raises(ConfigError):
        configure(sec, OLD)


def test_audit_keeps_user_pseudonyms_consistent(sec, clock):
    secret = create_user("redaktor1", PW)
    rotate_master_key(OLD, NEW)
    clock["t"] += 90
    authenticate("redaktor1", PW, pyotp.TOTP(secret).at(clock["t"]))
    refs = {r["user_ref"] for r in read_audit() if r["event"] in {"user_created", "login_ok"}}
    assert len(refs) == 1  # ten sam pseudonim przed i po rotacji
    assert verify_audit_chain()


def test_wrong_old_passphrase_changes_nothing(sec):
    seed()
    create_user("redaktor1", PW)
    before = snapshot(sec)
    n_audit = len(read_audit())
    for bad in ("zle-haslo", "", "x" * 2000, None, 123):
        with pytest.raises(AuthenticationError) as info:
            rotate_master_key(bad, NEW)  # type: ignore[arg-type]
        assert info.value.code == "wrong_master_passphrase"
    assert snapshot(sec) == before
    assert len(read_audit()) == n_audit  # brak wpisu audytu przy błędzie


@pytest.mark.parametrize("bad", ["", "x" * 1025, None, 5, b"bytes"])
def test_invalid_new_passphrase_is_rejected_without_changes(sec, bad):
    seed()
    before = snapshot(sec)
    with pytest.raises(ConfigError) as info:
        rotate_master_key(OLD, bad)
    assert info.value.code == "passphrase_invalid"
    assert snapshot(sec) == before


def test_new_passphrase_is_nfc_normalized(sec):
    decomposed = unicodedata.normalize("NFD", "żółć-hasło-główne")
    composed = unicodedata.normalize("NFC", decomposed)
    assert decomposed != composed
    rotate_master_key(OLD, decomposed)
    reopen(sec, composed)  # działa forma złożona
    reopen(sec, decomposed)  # i rozłożona


def test_rotation_requires_configured_module(sec):
    reset()
    with pytest.raises(ConfigError):
        rotate_master_key(OLD, NEW)


def test_legacy_store_with_non_nfc_passphrase_still_opens_and_rotates(tmp_path):
    raw = unicodedata.normalize("NFD", "żółć-stare-hasło")  # magazyn sprzed reguły NFC
    directory = tmp_path / "legacy"
    directory.mkdir()
    salt = os.urandom(16)
    master = security.derive_key(raw, salt)
    (directory / "master.salt").write_bytes(salt)
    (directory / "master.check").write_bytes(security.encrypt_blob(b"anon-security-v1", master))
    reset()
    configure(directory, raw)
    save_mapping("job_000000000001", "d1", b"x")
    rotate_master_key(raw, NEW)
    reopen(directory, NEW)
    assert load_mapping("job_000000000001", "d1") == b"x"


@pytest.mark.parametrize("target", ["_copy_mappings", "_copy_users", "_copy_audit", "_verify_new"])
def test_failure_while_building_restores_previous_state(sec, monkeypatch, target):
    data = seed()
    create_user("redaktor1", PW)
    before = snapshot(sec)

    def boom(*_a, **_k):
        raise RuntimeError("awaria wstrzyknięta")

    monkeypatch.setattr(rotation, target, boom)
    with pytest.raises(RuntimeError):
        rotate_master_key(OLD, NEW)
    monkeypatch.undo()

    assert snapshot(sec) == before  # także brak rotation.new
    assert_all_readable(data)  # stan modułu w pamięci wciąż stary
    reopen(sec, OLD)
    assert_all_readable(data)
    assert verify_audit_chain()


def test_failure_after_half_of_mappings_leaves_no_trace(sec, monkeypatch):
    data = seed(6)
    before = snapshot(sec)
    real = rotation.encrypt_blob
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 4:
            raise RuntimeError("awaria wstrzyknięta")
        return real(*args, **kwargs)

    monkeypatch.setattr(rotation, "encrypt_blob", flaky)
    with pytest.raises(RuntimeError):
        rotate_master_key(OLD, NEW)
    monkeypatch.undo()
    assert snapshot(sec) == before
    assert_all_readable(data)


def _fail_replace_from(monkeypatch, nth: int, *, forever: bool):
    """os.replace kończy się błędem od wywołania `nth` (raz albo bez końca do `lift()`)."""
    real = os.replace
    state = {"n": 0, "active": True}

    def fake(src, dst, *a, **k):
        state["n"] += 1
        if state["active"] and (state["n"] == nth or (forever and state["n"] > nth)):
            raise OSError("awaria wstrzyknięta: C:\\tajna\\sciezka")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", fake)
    return state


@pytest.mark.parametrize("nth", range(1, 10))
def test_failure_of_any_file_replace_restores_previous_state(sec, monkeypatch, nth):
    data = seed()
    create_user("redaktor1", PW)
    before = snapshot(sec)
    _fail_replace_from(monkeypatch, nth, forever=False)

    with pytest.raises(SecurityError) as info:
        rotate_master_key(OLD, NEW)
    monkeypatch.undo()

    assert info.value.code == "rotation_failed"
    assert "tajna" not in str(info.value) and "C:" not in str(info.value)
    assert snapshot(sec) == before
    assert_all_readable(data)
    reopen(sec, OLD)
    assert_all_readable(data)
    assert verify_audit_chain()


@pytest.mark.parametrize("nth", [5, 7, 9])
def test_interrupted_swap_is_rolled_back_on_next_start(sec, monkeypatch, nth):
    """Awaria także podczas wycofania (jak ubicie procesu): configure() dokańcza wycofanie."""
    data = seed()
    before = snapshot(sec)
    state = _fail_replace_from(monkeypatch, nth, forever=True)
    with pytest.raises(SecurityError):
        rotate_master_key(OLD, NEW)
    state["active"] = False
    monkeypatch.undo()

    reopen(sec, OLD)  # configure() wycofuje niezatwierdzoną rotację
    assert_all_readable(data)
    assert snapshot(sec) == before
    assert verify_audit_chain()


def test_leftovers_of_committed_rotation_are_cleaned_on_start(sec):
    data = seed()
    rotate_master_key(OLD, NEW)
    junk = sec / recovery.DONE_DIR
    junk.mkdir()
    (junk / "security.db").write_bytes(b"stare")
    (sec / recovery.NEW_DIR).mkdir()
    reopen(sec, NEW)
    assert set(snapshot(sec)) == CLEAN_NAMES
    assert_all_readable(data)


def test_parallel_readers_and_writers_never_see_corrupted_data(sec):
    data = seed(8)
    stop = threading.Event()
    errors: list[BaseException] = []
    written: dict[tuple[str, str], bytes] = {}

    def reader():
        while not stop.is_set():
            for (job_id, det_id), blob in data.items():
                try:
                    assert load_mapping(job_id, det_id) == blob
                except BaseException as exc:  # noqa: BLE001
                    errors.append(exc)
                    return

    def writer():
        i = 0
        while not stop.is_set():
            key = ("job_aaaaaaaaaaaa", f"w{i}")
            value = f"zapis-{i}".encode()
            try:
                save_mapping(*key, value)
                written[key] = value
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)
                return
            i += 1

    threads = [threading.Thread(target=reader) for _ in range(3)] + [
        threading.Thread(target=writer)
    ]
    for t in threads:
        t.start()
    try:
        rotate_master_key(OLD, NEW)
        rotate_master_key(NEW, OLD)
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=60)

    assert errors == []
    assert written
    assert_all_readable(data)
    assert_all_readable(written)
    reopen(sec, OLD)
    assert_all_readable(written)
    assert verify_audit_chain()


def test_repeated_rotation_on_rotated_store(sec):
    data = seed()
    rotate_master_key(OLD, NEW)
    with pytest.raises(AuthenticationError):
        rotate_master_key(OLD, "trzecie-haslo")  # stare hasło już nie działa
    rotate_master_key(NEW, "trzecie-haslo-3")
    assert_all_readable(data)
    assert [r["event"] for r in read_audit()].count("master_rotated") == 2
    assert verify_audit_chain()
    reopen(sec, "trzecie-haslo-3")
    assert_all_readable(data)
    assert set(snapshot(sec)) == CLEAN_NAMES


def test_rotation_refused_while_lock_is_held(sec):
    seed()
    before = snapshot(sec)
    with recovery.exclusive(sec), pytest.raises(ConfigError) as info:
        rotate_master_key(OLD, NEW)
    assert info.value.code == "rotation_in_progress"
    assert snapshot(sec) == before


def test_tampered_audit_log_blocks_rotation(sec):
    create_user("redaktor1", PW)
    conn = sqlite3.connect(sec / "security.db")
    with conn:
        conn.execute("DROP TRIGGER audit_no_update")
        conn.execute("UPDATE audit SET event='x' WHERE id=1")
    conn.close()
    read_audit()  # otwarcie bazy odtwarza trigger; stan do porównania zdejmujemy po nim
    before = snapshot(sec)
    with pytest.raises(SecurityError) as info:
        rotate_master_key(OLD, NEW)
    assert info.value.code == "audit_chain_invalid"
    assert snapshot(sec) == before


def test_corrupted_mapping_blocks_rotation_without_changes(sec):
    seed()
    conn = sqlite3.connect(sec / "security.db")
    with conn:
        conn.execute(
            "UPDATE mappings SET blob = CAST(substr(blob,1,20) || x'00' || substr(blob,22) AS BLOB)"
        )
    conn.close()
    before = snapshot(sec)
    with pytest.raises(DecryptionError):
        rotate_master_key(OLD, NEW)
    assert snapshot(sec) == before


def test_rotation_does_not_log_secrets(sec, caplog):
    seed()
    caplog.set_level("DEBUG")
    rotate_master_key(OLD, NEW)
    with pytest.raises(AuthenticationError):
        rotate_master_key("inne-zle-haslo", NEW)
    text = caplog.text
    assert OLD not in text and NEW not in text and "inne-zle-haslo" not in text
    for row in read_audit():
        assert OLD not in row["details"] and NEW not in row["details"]


@pytest.mark.slow
def test_rotation_of_100_mappings_of_1_mib(sec):
    # magazyn + nowy magazyn + kopia + zapas: ok. 4x rozmiar danych
    if shutil.disk_usage(sec).free < NEEDED_FREE_BYTES:
        pytest.skip("Za mało wolnego miejsca na dysku tymczasowym (potrzeba ok. 600 MB).")
    expected: dict[tuple[str, str], bytes] = {}
    for i in range(100):
        blob = hashlib.sha256(str(i).encode()).digest() * (1024 * 1024 // 32)
        key = (f"job_{i:012x}", "big")
        save_mapping(*key, blob)
        expected[key] = hashlib.sha256(blob).digest()
    rotate_master_key(OLD, NEW)
    reopen(sec, NEW)
    for (job_id, det_id), digest in expected.items():
        assert hashlib.sha256(load_mapping(job_id, det_id)).digest() == digest
    assert set(snapshot(sec)) == CLEAN_NAMES
