"""Macierz zagrożeń (docs/testy_bezpieczenstwa.md): testy uzupełniające luki w pokryciu.

Testy z `xfail(strict=True)` opisują POPRAWNE zachowanie dla znanych luk w kodzie (lista w
dokumencie). Nie naprawiamy ich bez zgody A. Gdy luka zostanie naprawiona, test zacznie
przechodzić i `strict` zgłosi błąd, więc trzeba wtedy zdjąć znacznik.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pyotp
import pytest

import security
from security import (
    AuthenticationError,
    AuthorizationError,
    ConfigError,
    DecryptionError,
    NotFoundError,
    audit,
    authenticate,
    authorize_restore,
    configure,
    create_user,
    delete_mappings,
    export_backup,
    get_session,
    import_backup,
    load_mapping,
    logout,
    read_audit,
    reset,
    rotate_master_key,
    save_mapping,
    verify_audit_chain,
)
from security import users as users_mod

MASTER = "haslo-glowne-testowe"
PW = "silne-haslo"
JOB = "job_0123456789ab"
POSIX_ONLY = pytest.mark.skipif(sys.platform == "win32", reason="Windows: brak bitów POSIX")


def totp(secret: str, t: float) -> str:
    return pyotp.TOTP(secret).at(t)


def login(clock, name: str, role: str = "editor"):
    secret = create_user(name, PW, role)
    return secret, authenticate(name, PW, totp(secret, clock["t"]))


def sql(sec: Path, statement: str, params: tuple = (), *, drop_triggers: bool = False) -> None:
    with closing(sqlite3.connect(sec / "security.db", timeout=10)) as conn:
        if drop_triggers:
            conn.execute("DROP TRIGGER IF EXISTS audit_no_update")
            conn.execute("DROP TRIGGER IF EXISTS audit_no_delete")
        conn.execute(statement, params)
        conn.commit()


def scalar(sec: Path, statement: str, params: tuple = ()):
    with closing(sqlite3.connect(sec / "security.db", timeout=10)) as conn:
        return conn.execute(statement, params).fetchone()[0]


def tables_intact(sec: Path, *, users: int, mappings: int) -> None:
    read_audit()  # otwarcie bazy tworzy schemat, jeśli jeszcze go nie ma
    assert scalar(sec, "SELECT COUNT(*) FROM users") == users
    assert scalar(sec, "SELECT COUNT(*) FROM mappings") == mappings


# --- 1. wstrzyknięcie SQL ------------------------------------------------------------------------
SQLI = [
    "' OR '1'='1",
    "'; DROP TABLE users;--",
    '" OR ""="',
    "admin'--",
    "a' UNION SELECT * FROM users--",
    "x'); DELETE FROM mappings;--",
    "%",
    "job_%",
    "1; PRAGMA writable_schema=ON",
]


@pytest.mark.parametrize("payload", SQLI)
def test_sqli_in_login(sec, clock, payload):
    create_user("redaktor1", PW)
    save_mapping(JOB, "d", b"x")
    with pytest.raises(AuthenticationError):
        authenticate(payload, PW, "123456")
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1" + payload, PW, "123456")
    with pytest.raises(ValueError):
        create_user(payload, PW)
    tables_intact(sec, users=1, mappings=1)


@pytest.mark.parametrize("payload", SQLI)
def test_sqli_in_password_is_just_data(sec, clock, payload):
    password = payload + "-dlugie-haslo"
    secret = create_user("sqli-user", password)
    assert authenticate("sqli-user", password, totp(secret, clock["t"])).login == "sqli-user"
    clock["t"] += 60
    with pytest.raises(AuthenticationError):
        authenticate("sqli-user", payload, totp(secret, clock["t"]))
    tables_intact(sec, users=1, mappings=0)


@pytest.mark.parametrize("payload", SQLI)
def test_sqli_in_job_id_and_det_id(sec, clock, payload):
    save_mapping(JOB, "d", b"x")
    secret, sess = login(clock, "szef1", "authorized")
    clock["t"] += 30
    for call in (
        lambda: save_mapping(payload, "d", b"x"),
        lambda: save_mapping(JOB, payload, b"x"),
        lambda: load_mapping(payload, "d"),
        lambda: load_mapping(JOB, payload),
        lambda: delete_mappings(payload),
        lambda: audit("e", "u1", payload, {}),
        lambda: authorize_restore(sess, payload, totp(secret, clock["t"])),
    ):
        with pytest.raises(ValueError):
            call()
    tables_intact(sec, users=1, mappings=1)
    assert load_mapping(JOB, "d") == b"x"
    assert verify_audit_chain()


# --- 2. login: homoglify, znaki sterujące, bajt zerowy, długość ----------------------------------
BAD_LOGINS = [
    "аdmin1",  # cyrylickie „а"
    "redаktor1",
    "ｒｅｄａｋｔｏｒ１",  # pełnej szerokości
    "ſredaktor",  # długie „s"
    "redaktor1\x00",
    "\x00redaktor1",
    "red\x00aktor1",
    "redaktor1\t",
    "redaktor1\r\n",
    "red\x1faktor",
    "redaktor\x7f1",
    "red\u200baktor1",  # spacja zerowej szerokości
    "redaktor1\u202e",  # nadpisanie kierunku pisma
    " redaktor1",
    "redaktor1 ",
    "ab",
    "a" * 65,
    "",
]


@pytest.mark.parametrize("bad", BAD_LOGINS)
def test_create_user_rejects_odd_logins(sec, bad):
    with pytest.raises(ValueError):
        create_user(bad, PW)
    tables_intact(sec, users=0, mappings=0)


def test_homoglyph_login_cannot_reach_existing_account(sec, clock):
    secret = create_user("admin1", PW, "authorized")
    for fake in ("аdmin1", "admin1\x00", "admin1\x00evil", "ａｄｍｉｎ１", "admin1 "):
        with pytest.raises(AuthenticationError) as info:
            authenticate(fake, PW, totp(secret, clock["t"]))
        assert str(info.value) == "Nieprawidłowe dane logowania."
    assert scalar(sec, "SELECT COUNT(*) FROM sessions") == 0


def test_login_length_boundaries(clock):
    for name in ("abc", "a" * 64):
        secret = create_user(name, PW)
        assert authenticate(name, PW, totp(secret, clock["t"])).login == name


# --- 3. TOTP: okno tolerancji i kolejność kroków -------------------------------------------------
def test_totp_next_step_is_accepted(clock):
    secret = create_user("redaktor1", PW)
    assert authenticate("redaktor1", PW, totp(secret, clock["t"] + 30)).login == "redaktor1"


@pytest.mark.parametrize("offset", [-60, 60, -300, 300])
def test_totp_outside_window_is_rejected(clock, offset):
    secret = create_user("redaktor1", PW)
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", PW, totp(secret, clock["t"] + offset))


@pytest.mark.parametrize("older_offset", [0, -30])
def test_totp_older_step_is_rejected_after_a_newer_one_was_used(clock, older_offset):
    secret = create_user("redaktor1", PW)
    authenticate("redaktor1", PW, totp(secret, clock["t"] + 30))  # krok N+1
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", PW, totp(secret, clock["t"] + older_offset))


# --- 4. blokada konta: jednakowe odpowiedzi ------------------------------------------------------
def test_all_login_failures_look_the_same(clock):
    good = create_user("redaktor1", PW)
    locked_secret = create_user("zablokowany", PW)
    for _ in range(users_mod.MAX_FAILED):
        with pytest.raises(AuthenticationError):
            authenticate("zablokowany", "zle-haslo-123", "000000")
    cases = {
        "złe hasło": ("redaktor1", "zle-haslo-123", totp(good, clock["t"])),
        "zły kod": ("redaktor1", PW, "000000"),
        "brak konta": ("nie-ma-takiego", PW, totp(good, clock["t"])),
        "konto zablokowane": ("zablokowany", PW, totp(locked_secret, clock["t"])),
        "zły format kodu": ("redaktor1", PW, "12345"),
    }
    seen = set()
    for name, args in cases.items():
        with pytest.raises(AuthenticationError) as info:
            authenticate(*args)
        seen.add((type(info.value), str(info.value), info.value.code))
        assert name  # (etykieta przypadku przy ewentualnym błędzie)
    assert len(seen) == 1


# --- 5. sesje ------------------------------------------------------------------------------------
def test_every_single_character_change_of_token_is_rejected(clock):
    _, sess = login(clock, "redaktor1")
    for i, ch in enumerate(sess.token):
        other = "0" if ch != "0" else "1"
        with pytest.raises(AuthorizationError):
            get_session(sess.token[:i] + other + sess.token[i + 1 :])
    assert get_session(sess.token).login == "redaktor1"


def test_token_variants_are_rejected(clock):
    _, sess = login(clock, "redaktor1")
    t = sess.token
    for bad in (t.upper(), t + " ", t + "\n", " " + t, t[:-1], t + "0", "0x" + t, t + "\x00"):
        with pytest.raises(AuthorizationError):
            get_session(bad)
    assert get_session(t).login == "redaktor1"


def test_sessions_are_independent(clock):
    secret, first = login(clock, "redaktor1")
    clock["t"] += 31
    second = authenticate("redaktor1", PW, totp(secret, clock["t"]))
    logout(first.token)
    with pytest.raises(AuthorizationError):
        get_session(first.token)
    assert get_session(second.token).login == "redaktor1"


@pytest.mark.xfail(
    strict=True,
    reason="LUKA L-3: sesja przeżywa usunięcie konta i dziedziczy rolę nowego konta o tym loginie",
)
def test_session_does_not_survive_recreation_of_the_account(sec, clock):
    _, old = login(clock, "redaktor1", "editor")
    sql(sec, "DELETE FROM users WHERE login='redaktor1'")
    create_user("redaktor1", PW, "authorized")
    with pytest.raises(AuthorizationError):
        get_session(old.token)


# --- 6. authorize_restore: audyt przy każdej odmowie ---------------------------------------------
def _last(event: str) -> dict:
    rows = [r for r in read_audit() if r["event"] == event]
    return rows[-1]


def test_restore_denial_is_audited_for_every_reason(sec, clock):
    reasons = {}
    # sesja
    forged = security.Session("0" * 64, "x", "authorized", 9e12)
    with pytest.raises(AuthorizationError):
        authorize_restore(forged, JOB, "123456")
    reasons["session"] = _last("restore_denied")
    # rola
    secret, editor = login(clock, "redaktor1", "editor")
    clock["t"] += 30
    with pytest.raises(AuthorizationError):
        authorize_restore(editor, JOB, totp(secret, clock["t"]))
    reasons["role"] = _last("restore_denied")
    # zły kod
    secret, boss = login(clock, "szef1", "authorized")
    clock["t"] += 30
    with pytest.raises(AuthenticationError):
        authorize_restore(boss, JOB, "000000")
    reasons["totp_invalid"] = _last("restore_denied")
    # kod z logowania (ten sam krok)
    secret2, boss2 = login(clock, "szef2", "authorized")
    with pytest.raises(AuthenticationError):
        authorize_restore(boss2, JOB, totp(secret2, clock["t"]))
    reasons["totp_reused"] = _last("restore_denied")
    # blokada
    for _ in range(users_mod.MAX_FAILED):
        with pytest.raises(AuthenticationError):
            authorize_restore(boss, JOB, "000000")
    with pytest.raises(AuthenticationError):
        authorize_restore(boss, JOB, totp(secret, clock["t"]))
    reasons["locked"] = _last("restore_denied")

    for reason, entry in reasons.items():
        assert entry["job_id"] == JOB, reason
        assert f'"reason":"{reason}"' in entry["details"], reason
    assert "restore" not in [r["event"] for r in read_audit()]
    assert verify_audit_chain()


# --- 7. audyt ------------------------------------------------------------------------------------
def _fill(n: int) -> None:
    for i in range(n):
        audit("e", "u1", JOB, {"i": i})


def test_audit_deleting_an_entry_from_the_middle_is_detected(sec):
    _fill(4)
    sql(sec, "DELETE FROM audit WHERE id=2", drop_triggers=True)
    assert not verify_audit_chain()


def test_audit_forged_appended_entry_is_detected(sec):
    _fill(2)
    last = scalar(sec, "SELECT hash FROM audit ORDER BY id DESC LIMIT 1")
    sql(
        sec,
        "INSERT INTO audit (ts, event, user_ref, job_id, details, prev_hash, hash)"
        " VALUES (?,?,?,?,?,?,?)",
        (1.0, "fałszywy", "system", None, "{}", last, "f" * 64),
    )
    assert not verify_audit_chain()


def test_audit_swapping_two_entries_is_detected(sec):
    _fill(3)
    with closing(sqlite3.connect(sec / "security.db")) as conn:
        conn.execute("DROP TRIGGER audit_no_update")
        a, b = conn.execute("SELECT event, details FROM audit WHERE id IN (1,2) ORDER BY id")
        conn.execute("UPDATE audit SET event=?, details=? WHERE id=1", (b[0] + "x", b[1]))
        conn.commit()
    assert not verify_audit_chain()
    assert a


def test_audit_anchor_from_another_store_is_rejected(sec, tmp_path):
    _fill(3)
    anchor = (sec / "audit.anchor").read_bytes()
    other = tmp_path / "inny"
    reset()
    configure(other, "zupelnie-inne-haslo-glowne")
    audit("e", "u1", JOB, {})
    reset()
    configure(sec, MASTER)
    (sec / "audit.anchor").write_bytes((other / "audit.anchor").read_bytes())
    assert not verify_audit_chain()
    (sec / "audit.anchor").write_bytes(anchor)
    assert verify_audit_chain()


@pytest.mark.xfail(
    strict=True,
    reason="LUKA L-4: obcięcie końca logu + przywrócenie starej, poprawnej kotwicy nie jest "
    "wykrywane (potrzebna kopia kotwicy poza maszyną)",
)
def test_audit_truncation_with_rolled_back_anchor_is_detected(sec):
    _fill(2)
    old_anchor = (sec / "audit.anchor").read_bytes()
    _fill(2)
    sql(sec, "DELETE FROM audit WHERE id>2", drop_triggers=True)
    (sec / "audit.anchor").write_bytes(old_anchor)
    assert not verify_audit_chain()


# --- 8. magazyn: blob ----------------------------------------------------------------------------
@pytest.mark.parametrize("where", ["nonce", "ciphertext", "tag"])
def test_store_blob_tampering_is_detected(sec, where):
    save_mapping(JOB, "d", b"tajne dane o dlugosci kilkunastu bajtow")
    blob = bytearray(scalar(sec, "SELECT blob FROM mappings"))
    index = {"nonce": 3, "ciphertext": 12 + 5, "tag": len(blob) - 2}[where]
    blob[index] ^= 0x01
    sql(sec, "UPDATE mappings SET blob=?", (bytes(blob),))
    with pytest.raises(DecryptionError):
        load_mapping(JOB, "d")


def test_store_blob_moved_to_another_job_is_detected(sec):
    save_mapping("job_aaaaaaaaaaaa", "d", b"jedno")
    save_mapping("job_bbbbbbbbbbbb", "d", b"drugie")
    blob = scalar(sec, "SELECT blob FROM mappings WHERE job_id='job_aaaaaaaaaaaa'")
    sql(sec, "UPDATE mappings SET blob=? WHERE job_id='job_bbbbbbbbbbbb'", (blob,))
    with pytest.raises(DecryptionError):
        load_mapping("job_bbbbbbbbbbbb", "d")


@pytest.mark.parametrize("stored", [b"", b"x", b"\x00" * 20, b"\x00" * 28])
def test_store_empty_or_short_stored_blob_is_decryption_error(sec, stored):
    save_mapping(JOB, "d", b"tresc")
    sql(sec, "UPDATE mappings SET blob=?", (stored,))
    with pytest.raises(DecryptionError):
        load_mapping(JOB, "d")


def test_store_empty_and_large_payloads_roundtrip():
    save_mapping(JOB, "pusty", b"")
    assert load_mapping(JOB, "pusty") == b""
    big = os.urandom(5 * 1024 * 1024)
    save_mapping(JOB, "duzy", big)
    assert load_mapping(JOB, "duzy") == big


@pytest.mark.parametrize("bad", [None, "tekst", 5, [b"x"]])
def test_store_rejects_non_bytes_payload_and_stores_nothing(sec, bad):
    with pytest.raises((TypeError, ValueError)):
        save_mapping(JOB, "d", bad)  # type: ignore[arg-type]
    tables_intact(sec, users=0, mappings=0)


class _HugeBlob(bytes):
    """Bajty o deklarowanej długości ponad każdy sensowny limit (bez alokowania pamięci)."""

    def __len__(self) -> int:
        return 2**40


@pytest.mark.xfail(
    strict=True, reason="LUKA L-5: brak górnego limitu rozmiaru blobu w save_mapping/load_mapping"
)
def test_store_rejects_oversized_blob(sec):
    with pytest.raises(ValueError):
        save_mapping(JOB, "d", _HugeBlob(b"x"))
    tables_intact(sec, users=0, mappings=0)


# --- 9. identyfikatory jako ścieżki --------------------------------------------------------------
PATH_IDS = [
    "../x",
    "..\\x",
    "..\\..\\x",
    "a/b",
    "a\\b",
    "C:\\x",
    "C:/x",
    "/etc/passwd",
    "~/x",
    "a\x00b",
    "a b",
    "ł",
    "",
    "x" * 129,
]
HARMLESS_IDS = [
    "..",
    ".",
    "...",
    "con",
    "NUL",
    ":",
    "a:b",
]  # wzorzec je dopuszcza, ale to tylko dane


@pytest.mark.parametrize("bad", PATH_IDS)
def test_path_like_ids_are_rejected(sec, bad):
    for call in (
        lambda: save_mapping(bad, "d", b"x"),
        lambda: save_mapping(JOB, bad, b"x"),
        lambda: load_mapping(bad, "d"),
        lambda: load_mapping(JOB, bad),
    ):
        with pytest.raises(ValueError):
            call()
    tables_intact(sec, users=0, mappings=0)


@pytest.mark.parametrize("ident", HARMLESS_IDS)
def test_ids_allowed_by_pattern_never_become_file_names(sec, ident):
    parent = sec.parent
    delete_mappings(JOB)  # wymusza utworzenie bazy i kotwicy przed zdjęciem stanu
    before_data, before_parent = sorted(os.listdir(sec)), sorted(os.listdir(parent))
    save_mapping(ident, ident, b"x")
    assert load_mapping(ident, ident) == b"x"
    assert delete_mappings(JOB) == 0
    assert sorted(os.listdir(sec)) == before_data and sorted(os.listdir(parent)) == before_parent


@pytest.mark.xfail(strict=True, reason="LUKA L-1: wzorzec identyfikatorów przepuszcza końcowy \\n")
@pytest.mark.parametrize("ident", ["job1\n", "a\n"])
def test_ids_with_trailing_newline_are_rejected(sec, ident):
    with pytest.raises(ValueError):
        save_mapping(ident, "d", b"x")
    with pytest.raises(ValueError):
        save_mapping(JOB, ident, b"x")


@pytest.mark.xfail(strict=True, reason="LUKA L-1: audit.JOB_ID sprawdzany przez match i $")
def test_audit_job_id_with_trailing_newline_is_rejected(sec):
    with pytest.raises(ValueError):
        audit("e", "u1", JOB + "\n", {})


@pytest.mark.xfail(strict=True, reason="LUKA L-2: nie-tekstowe identyfikatory dają TypeError")
@pytest.mark.parametrize("bad", [None, 5, b"job", ["x"]])
def test_non_string_ids_raise_value_error(bad):
    with pytest.raises(ValueError):
        save_mapping(bad, "d", b"x")  # type: ignore[arg-type]


# --- 10. uprawnienia plików ----------------------------------------------------------------------
@POSIX_ONLY
def test_every_file_of_the_store_is_private_after_all_flows(sec, tmp_path, clock):
    secret, boss = login(clock, "szef1", "authorized")
    save_mapping(JOB, "d", b"tajne")
    rotate_master_key(MASTER, "nowe-haslo-glowne-2")
    backup = tmp_path / "kopia.bak"
    export_backup(backup, "haslo-kopii-1")
    target = tmp_path / "przywrocony"
    import_backup(backup, "haslo-kopii-1", target)
    assert sec.stat().st_mode & 0o077 == 0
    assert target.stat().st_mode & 0o077 == 0
    for folder in (sec, target):
        for path in folder.iterdir():
            assert path.stat().st_mode & 0o077 == 0, path.name
    assert backup.stat().st_mode & 0o077 == 0
    assert (sec / "security.db").stat().st_mode & 0o777 == 0o600


# --- 11. logi: brak sekretów ---------------------------------------------------------------------
def test_no_secret_appears_in_logs_or_output_during_all_flows(sec, tmp_path, clock, caplog, capfd):
    caplog.set_level(logging.DEBUG)
    content = b"TAJNA-TRESC-MAPOWANIA-XYZ"
    new_master = "nowe-haslo-glowne-2"
    backup_pw = "haslo-kopii-1"
    secret = create_user("redaktor1", PW)
    code = totp(secret, clock["t"])
    authenticate("redaktor1", PW, code)
    with pytest.raises(AuthenticationError):
        authenticate("redaktor1", "zle-haslo-123", "000000")
    boss_secret, boss = login(clock, "szef1", "authorized")
    clock["t"] += 30
    restore_code = totp(boss_secret, clock["t"])
    authorize_restore(boss, JOB, restore_code)
    save_mapping(JOB, "d", content)
    load_mapping(JOB, "d")
    delete_mappings(JOB)
    key_hex = security.config.subkey("store").hex()
    rotate_master_key(MASTER, new_master)
    export_backup(tmp_path / "kopia.bak", backup_pw)
    import_backup(tmp_path / "kopia.bak", backup_pw, tmp_path / "cel")
    with pytest.raises(AuthenticationError):
        rotate_master_key("zle-stare-haslo", "x" * 12)

    out, err = capfd.readouterr()
    text = caplog.text + out + err
    for forbidden in (
        PW, MASTER, new_master, backup_pw, "zle-haslo-123", "zle-stare-haslo", secret,
        boss_secret, content.decode(), content.hex(), key_hex, "redaktor1", "szef1",
        str(tmp_path), str(sec),
    ):  # fmt: skip
        assert forbidden not in text, forbidden
    for one_time in (code, restore_code):
        assert not re.search(rf"(?<![\d.]){one_time}(?!\d)", text), "kod TOTP w logu"


# --- 12. wyjątki: bez ścieżek i danych -----------------------------------------------------------
def _exceptions(sec: Path, tmp_path: Path, clock) -> list[BaseException]:
    found: list[BaseException] = []

    def capture(fn) -> None:
        try:
            fn()
        except BaseException as exc:  # noqa: BLE001
            found.append(exc)
        else:
            raise AssertionError(f"oczekiwano wyjątku: {fn.__code__.co_firstlineno}")

    secret = create_user("redaktor1", PW)
    save_mapping(JOB, "d", b"TAJNA-TRESC")
    backup = tmp_path / "kopia.bak"
    export_backup(backup, "haslo-kopii-1")
    (tmp_path / "zajety").mkdir()
    (tmp_path / "zajety" / "plik").write_bytes(b"x")
    capture(lambda: authenticate("redaktor1", "zle-haslo-123", totp(secret, clock["t"])))
    capture(lambda: authenticate("nie-ma", PW, "000000"))
    capture(lambda: get_session("0" * 64))
    capture(lambda: load_mapping(JOB, "brak"))
    capture(lambda: load_mapping("../x", "d"))
    capture(lambda: save_mapping(JOB, "d", None))  # type: ignore[arg-type]
    capture(lambda: delete_mappings("../x"))
    capture(lambda: create_user("redaktor1", PW))
    capture(lambda: rotate_master_key("zle-haslo", "nowe-haslo-glowne-2"))
    capture(lambda: rotate_master_key(MASTER, ""))
    capture(lambda: export_backup(backup, "haslo-kopii-1"))
    capture(lambda: export_backup(sec / "w-katalogu-danych.bak", "haslo-kopii-1"))
    capture(lambda: import_backup(backup, "zle-haslo-kopii", tmp_path / "cel1"))
    capture(lambda: import_backup(backup, "haslo-kopii-1", tmp_path / "zajety"))
    capture(lambda: import_backup(tmp_path / "brak.bak", "haslo-kopii-1", tmp_path / "cel2"))
    capture(lambda: import_backup(backup, "haslo-kopii-1", tmp_path / "zajety" / "plik" / "cel"))

    blob = scalar(sec, "SELECT blob FROM mappings")
    sql(sec, "UPDATE mappings SET blob=?", (blob[:-1] + bytes([blob[-1] ^ 1]),))
    capture(lambda: load_mapping(JOB, "d"))

    reset()
    capture(lambda: load_mapping(JOB, "d"))
    capture(lambda: configure(sec, "zle-haslo-glowne"))
    configure(sec, MASTER)
    (sec / "security.db").write_bytes(b"to nie jest baza sqlite" * 100)
    capture(lambda: load_mapping(JOB, "d"))
    return found


def test_no_exception_reveals_paths_secrets_or_data(sec, tmp_path, clock):
    exceptions = _exceptions(sec, tmp_path, clock)
    assert len(exceptions) >= 18
    forbidden = (
        str(sec), str(tmp_path), "security.db", "master.salt", "master.check", "audit.anchor",
        "Traceback", "TAJNA-TRESC", PW, MASTER, "haslo-kopii-1", "zle-haslo",
        "C:\\", "/home", "/tmp",
    )  # fmt: skip
    for exc in exceptions:
        shown = f"{exc!s} {exc!r} {exc.args!r}"
        for item in forbidden:
            assert item not in shown, (type(exc).__name__, item)


@pytest.mark.xfail(
    strict=True, reason="LUKA L-6: configure() przepuszcza OSError z pełną ścieżką w komunikacie"
)
def test_configure_on_a_file_path_does_not_leak_the_path(tmp_path):
    reset()
    not_a_dir = tmp_path / "to_jest_plik"
    not_a_dir.write_bytes(b"x")
    with pytest.raises(ConfigError) as info:
        configure(not_a_dir, MASTER)
    assert str(not_a_dir) not in str(info.value)


@pytest.mark.xfail(
    strict=True,
    reason="UWAGA U-1 (decyzja A): loginy rozróżniają wielkość liter, więc 'Redaktor1' i "
    "'redaktor1' to dwa konta (ryzyko pomyłki i podszycia)",
)
def test_logins_differing_only_in_case_are_one_account(sec):
    create_user("redaktor1", PW)
    with pytest.raises(security.UserExistsError):
        create_user("Redaktor1", PW)


def test_anchor_file_is_valid_json_with_mac(sec):
    audit("e", "u1", JOB, {})
    doc = json.loads((sec / "audit.anchor").read_bytes())
    assert set(doc) == {"count", "last_hash", "mac"}
    assert NotFoundError  # (import używany w teście wyjątków wyżej)
