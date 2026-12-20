"""Kopia zapasowa: round-trip, uszkodzenia formatu, niebezpieczne wpisy, pusty katalog."""

from __future__ import annotations

import hashlib
import os
import shutil
import struct
import threading
import tracemalloc
from pathlib import Path

import pyotp
import pytest

import security
from security import (
    AuthorizationError,
    ConfigError,
    SecurityError,
    authenticate,
    configure,
    create_user,
    export_backup,
    get_session,
    import_backup,
    load_mapping,
    read_audit,
    reset,
    save_mapping,
    verify_audit_chain,
)
from security import backup as backup_mod
from security.crypto import derive_key

MASTER = "haslo-glowne-testowe"
BACKUP_PW = "inne-haslo-kopii-1"
PW = "silne-haslo"
HEADER = backup_mod._HEADER.size
BLOCK = backup_mod.BLOCK_SIZE
NEEDED_FREE_BYTES = 600 * 1024 * 1024


def listing(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


def seed(n: int = 4, size: int = 40) -> dict[tuple[str, str], bytes]:
    data = {}
    for i in range(n):
        key = (f"job_{i:012x}", f"det{i}")
        data[key] = os.urandom(size)
        save_mapping(*key, data[key])
    return data


def make_backup(tmp_path: Path, name: str = "kopia.bak") -> Path:
    path = tmp_path / name
    export_backup(path, BACKUP_PW)
    return path


def blocks(raw: bytes) -> list[bytes]:
    """Bloki pliku kopii wraz z 4-bajtową długością."""
    out, pos = [], HEADER
    while pos < len(raw):
        (size,) = struct.unpack(">I", raw[pos : pos + 4])
        out.append(raw[pos : pos + 4 + size])
        pos += 4 + size
    return out


def multi_block_backup(tmp_path: Path) -> tuple[Path, bytes]:
    save_mapping("job_000000000001", "duze", os.urandom(9 * 1024 * 1024))  # > 2 bloki
    path = make_backup(tmp_path)
    return path, path.read_bytes()


def expect_error(path: Path, code: str | None = None, target: Path | None = None) -> None:
    target = target or path.parent / "cel"
    before = listing(path.parent)
    with pytest.raises(SecurityError) as info:
        import_backup(path, BACKUP_PW, target)
    if code:
        assert info.value.code == code
    assert listing(path.parent) == before  # brak celu i plików tymczasowych
    assert not target.exists()


def test_roundtrip_restores_store_with_master_passphrase(sec, tmp_path, clock):
    data = seed()
    secret = create_user("redaktor1", PW)
    session = authenticate("redaktor1", PW, pyotp.TOTP(secret).at(clock["t"]))
    backup = make_backup(tmp_path)
    target = tmp_path / "przywrocony"

    import_backup(backup, BACKUP_PW, target)
    reset()
    configure(target, MASTER)  # hasło główne źródła, nie hasło kopii

    for (job_id, det_id), blob in data.items():
        assert load_mapping(job_id, det_id) == blob
    clock["t"] += 90
    assert authenticate("redaktor1", PW, pyotp.TOTP(secret).at(clock["t"])).login == "redaktor1"
    assert verify_audit_chain()
    assert "backup_exported" not in [r["event"] for r in read_audit()]  # wpis jest po migawce
    with pytest.raises(AuthorizationError):  # sesje nie wchodzą do kopii
        get_session(session.token)


def test_import_into_existing_empty_directory_and_without_configuration(sec, tmp_path):
    data = seed()
    backup = make_backup(tmp_path)
    target = tmp_path / "pusty"
    target.mkdir()
    reset()
    import_backup(backup, BACKUP_PW, target)
    configure(target, MASTER)
    assert_data = next(iter(data.items()))
    assert load_mapping(*assert_data[0]) == assert_data[1]


def test_import_uses_environment_directory(sec, tmp_path, monkeypatch):
    seed()
    backup = make_backup(tmp_path)
    reset()
    with pytest.raises(ConfigError):
        monkeypatch.delenv(security.config.ENV_DIR, raising=False)
        import_backup(backup, BACKUP_PW)
    monkeypatch.setenv(security.config.ENV_DIR, str(tmp_path / "z_env"))
    import_backup(backup, BACKUP_PW)
    assert (tmp_path / "z_env" / "security.db").is_file()


def test_export_writes_audit_entry_without_secrets(sec, tmp_path):
    make_backup(tmp_path)
    entry = [r for r in read_audit() if r["event"] == "backup_exported"]
    assert len(entry) == 1 and BACKUP_PW not in entry[0]["details"]
    assert verify_audit_chain()


def test_backup_file_contains_no_plaintext(sec, tmp_path):
    data = seed()
    create_user("redaktor1", PW)
    raw = make_backup(tmp_path).read_bytes()
    assert raw.startswith(backup_mod.MAGIC)
    forbidden = [b"SQLite format", b"redaktor1", b"CREATE TABLE", BACKUP_PW.encode()]
    forbidden += [(sec / "master.salt").read_bytes(), *data.values()]
    forbidden += [derive_key(MASTER, (sec / "master.salt").read_bytes())]
    for item in forbidden:
        assert item not in raw[HEADER:]  # (sól kopii w nagłówku jest jawna z założenia)


def test_every_export_is_unique_and_nonces_do_not_repeat(sec, tmp_path):
    save_mapping("job_000000000001", "duze", os.urandom(9 * 1024 * 1024))
    a = make_backup(tmp_path, "a.bak").read_bytes()
    b = make_backup(tmp_path, "b.bak").read_bytes()
    assert a != b and a[:HEADER] != b[:HEADER]
    nonces = [blk[4:16] for blk in blocks(a) + blocks(b)]
    assert len(blocks(a)) >= 3 and len(set(nonces)) == len(nonces)


def test_wrong_passphrase(sec, tmp_path):
    seed()
    backup = make_backup(tmp_path)
    for bad in ("zle-haslo-kopii", MASTER):  # hasło główne nie otwiera kopii
        before = listing(tmp_path)
        with pytest.raises(SecurityError) as info:
            import_backup(backup, bad, tmp_path / "cel")
        assert info.value.code == "backup_invalid"
        assert listing(tmp_path) == before


@pytest.mark.parametrize("bad", ["", None, 5, "x" * 1025])
def test_invalid_passphrase_type_or_length(sec, tmp_path, bad):
    seed()
    with pytest.raises(ConfigError):
        export_backup(tmp_path / "k.bak", bad)
    assert not (tmp_path / "k.bak").exists()
    backup = make_backup(tmp_path)
    with pytest.raises(ConfigError):
        import_backup(backup, bad, tmp_path / "cel")


def test_truncated_file_in_every_place(sec, tmp_path):
    _, raw = multi_block_backup(tmp_path)
    parts = blocks(raw)
    cuts = {0, 5, HEADER - 1, HEADER, HEADER + 2, HEADER + 100, len(raw) - 1, len(raw) - 17}
    cuts.add(len(raw) - len(parts[-1]))  # dokładnie na granicy bloków (brak ostatniego)
    cuts.add(HEADER + len(parts[0]))
    for cut in sorted(cuts):
        path = tmp_path / f"ciety_{cut}.bak"
        path.write_bytes(raw[:cut])
        expect_error(path)


def test_reordered_blocks(sec, tmp_path):
    _, raw = multi_block_backup(tmp_path)
    parts = blocks(raw)
    swapped = raw[:HEADER] + parts[1] + parts[0] + b"".join(parts[2:])
    path = tmp_path / "zamiana.bak"
    path.write_bytes(swapped)
    expect_error(path, "backup_invalid")
    dropped = tmp_path / "bez_srodka.bak"
    dropped.write_bytes(raw[:HEADER] + parts[0] + b"".join(parts[2:]))
    expect_error(dropped, "backup_invalid")


def test_appended_bytes_and_blocks(sec, tmp_path):
    _, raw = multi_block_backup(tmp_path)
    parts = blocks(raw)
    for name, extra in {
        "bajt": b"x",
        "zera": b"\x00" * 40,
        "blok": parts[0],
        "ostatni": parts[-1],
    }.items():
        path = tmp_path / f"dopisane_{name}.bak"
        path.write_bytes(raw + extra)
        expect_error(path, "backup_invalid")


@pytest.mark.parametrize("index", range(HEADER))
def test_damaged_header_byte(sec, tmp_path, index):
    seed()
    raw = bytearray(make_backup(tmp_path).read_bytes())
    raw[index] ^= 0x01
    path = tmp_path / "naglowek.bak"
    path.write_bytes(bytes(raw))
    expect_error(path)


def test_damaged_block_body(sec, tmp_path):
    seed()
    raw = bytearray(make_backup(tmp_path).read_bytes())
    raw[HEADER + 40] ^= 0x01
    path = tmp_path / "blok.bak"
    path.write_bytes(bytes(raw))
    expect_error(path, "backup_invalid")


def test_not_a_backup_and_empty_files(sec, tmp_path):
    for name, content in {"pusty": b"", "tekst": b"to nie jest kopia" * 10}.items():
        path = tmp_path / f"{name}.bak"
        path.write_bytes(content)
        expect_error(path, "backup_format")
    expect_error(tmp_path / "brak.bak", "backup_failed")


def crafted(tmp_path: Path, entries: list[tuple[str, bytes]]) -> Path:
    """Poprawnie zaszyfrowana kopia z DOWOLNYMI nazwami wpisów (atak na rozpakowywanie)."""
    src = tmp_path / "_src"
    src.mkdir(exist_ok=True)
    files = []
    for i, (name, content) in enumerate(entries):
        f = src / f"f{i}"
        f.write_bytes(content)
        files.append((name, f))
    salt = os.urandom(16)
    path = tmp_path / f"spreparowana_{os.urandom(3).hex()}.bak"
    backup_mod._write_archive(path, derive_key(BACKUP_PW, salt), salt, files)
    return path


@pytest.mark.parametrize(
    "name",
    [
        "..\\..\\x",
        "../x",
        "../../x",
        "/etc/x",
        "C:\\x",
        "C:/x",
        "security.db/../../x",
        "sub/security.db",
        "security.db\x00.txt",
        "x" * 200,
        "evil.txt",
        "Security.db",
        "",
    ],
)
def test_archive_with_path_traversal_or_unknown_name_is_rejected(sec, tmp_path, name):
    path = crafted(tmp_path, [("security.db", b"x"), (name, b"zlosliwe")])
    before = listing(tmp_path)
    with pytest.raises(SecurityError) as info:
        import_backup(path, BACKUP_PW, tmp_path / "cel")
    assert info.value.code in {"backup_unsafe_entry", "backup_invalid"}
    assert listing(tmp_path) == before
    assert not (tmp_path.parent / "x").exists() and not (tmp_path / "x").exists()


def test_archive_with_duplicate_entry_or_missing_files_is_rejected(sec, tmp_path):
    path = crafted(tmp_path, [("security.db", b"a"), ("security.db", b"b")])
    expect_error(path, "backup_unsafe_entry")
    only_db = crafted(tmp_path, [("security.db", b"nie jest sqlite")])
    expect_error(only_db, "backup_invalid", tmp_path / "cel2")


def test_archive_with_fake_database_is_rejected(sec, tmp_path):
    fake = [
        ("security.db", b"SQLite format 3\x00" + b"\x00" * 200),
        ("master.salt", os.urandom(16)),
        ("master.check", os.urandom(40)),
    ]
    expect_error(crafted(tmp_path, fake), "backup_invalid")


def test_import_refuses_non_empty_target(sec, tmp_path):
    seed()
    backup = make_backup(tmp_path)
    target = tmp_path / "zajety"
    target.mkdir()
    (target / "cenny.txt").write_bytes(b"nie ruszac")
    for hidden in (".ukryty", "security.db"):
        (target / hidden).write_bytes(b"x")
        with pytest.raises(SecurityError) as info:
            import_backup(backup, BACKUP_PW, target)
        assert info.value.code == "backup_target_not_empty"
    assert (target / "cenny.txt").read_bytes() == b"nie ruszac"
    assert listing(target) == [".ukryty", "cenny.txt", "security.db"]
    assert not [p for p in listing(tmp_path) if ".import-" in p]


def test_import_refuses_file_or_symlink_as_target(sec, tmp_path):
    seed()
    backup = make_backup(tmp_path)
    a_file = tmp_path / "plik"
    a_file.write_bytes(b"x")
    with pytest.raises(SecurityError):
        import_backup(backup, BACKUP_PW, a_file)
    real = tmp_path / "prawdziwy"
    real.mkdir()
    link = tmp_path / "link"
    try:
        link.symlink_to(real, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("system nie pozwala tworzyć dowiązań")
    with pytest.raises(SecurityError) as info:
        import_backup(backup, BACKUP_PW, link)
    assert info.value.code == "backup_target_not_empty"
    assert listing(real) == []


def test_export_refuses_existing_file_and_data_dir(sec, tmp_path):
    seed()
    backup = make_backup(tmp_path)
    original = backup.read_bytes()
    with pytest.raises(SecurityError) as info:
        export_backup(backup, "inne-haslo-9")
    assert info.value.code == "backup_target_exists"
    assert backup.read_bytes() == original
    before = listing(sec)
    with pytest.raises(SecurityError):
        export_backup(sec / "kopia.bak", BACKUP_PW)
    with pytest.raises(SecurityError):
        export_backup(tmp_path / "brak_katalogu" / "k.bak", BACKUP_PW)
    assert listing(sec) == before


def test_export_failure_leaves_no_files(sec, tmp_path, monkeypatch):
    seed()
    before_data, before_out = listing(sec), listing(tmp_path)

    def boom(*_a, **_k):
        raise OSError("awaria wstrzyknięta: C:\\tajna")

    for target in ("_write_archive", "_snapshot"):
        monkeypatch.setattr(backup_mod, target, boom)
        with pytest.raises(SecurityError) as info:
            export_backup(tmp_path / "k.bak", BACKUP_PW)
        assert info.value.code == "backup_failed" and "tajna" not in str(info.value)
        monkeypatch.undo()
        assert listing(sec) == before_data and listing(tmp_path) == before_out


def test_export_failure_in_the_middle_removes_partial_output(sec, tmp_path, monkeypatch):
    save_mapping("job_000000000001", "duze", os.urandom(9 * 1024 * 1024))
    before = listing(tmp_path)
    real = backup_mod.encrypt_blob
    calls = {"n": 0}

    def flaky(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("dysk pelny")
        return real(*args, **kwargs)

    monkeypatch.setattr(backup_mod, "encrypt_blob", flaky)
    with pytest.raises(SecurityError):
        export_backup(tmp_path / "k.bak", BACKUP_PW)
    monkeypatch.undo()
    assert listing(tmp_path) == before and not [p for p in listing(sec) if "tmp" in p]


def test_failed_audit_removes_the_backup(sec, tmp_path, monkeypatch):
    seed()

    def boom(*_a, **_k):
        raise RuntimeError("audyt niedostępny")

    monkeypatch.setattr(backup_mod, "audit", boom)
    with pytest.raises(RuntimeError):
        export_backup(tmp_path / "k.bak", BACKUP_PW)
    assert not (tmp_path / "k.bak").exists()


def test_import_failure_at_replace_leaves_target_untouched(sec, tmp_path, monkeypatch):
    seed()
    backup = make_backup(tmp_path)
    target = tmp_path / "pusty"
    target.mkdir()
    before = listing(tmp_path)

    def boom(*_a, **_k):
        raise OSError("awaria wstrzyknięta")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(SecurityError) as info:
        import_backup(backup, BACKUP_PW, target)
    monkeypatch.undo()
    assert info.value.code == "backup_failed"
    assert listing(tmp_path) == before and listing(target) == []


def test_export_during_parallel_writes_is_consistent(sec, tmp_path):
    seed()
    stop = threading.Event()
    written: dict[tuple[str, str], bytes] = {}
    errors: list[BaseException] = []

    def writer():
        i = 0
        while not stop.is_set():
            key = ("job_bbbbbbbbbbbb", f"w{i}")
            try:
                save_mapping(*key, f"zapis-{i}".encode())
                written[key] = f"zapis-{i}".encode()
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)
                return
            i += 1

    thread = threading.Thread(target=writer)
    thread.start()
    try:
        backup = make_backup(tmp_path)
    finally:
        stop.set()
        thread.join(timeout=60)
    assert errors == []
    target = tmp_path / "po_imporcie"
    import_backup(backup, BACKUP_PW, target)
    reset()
    configure(target, MASTER)
    assert verify_audit_chain()
    restored = [k for k in written if _readable(k)]
    assert restored  # co najmniej część zapisów weszła do migawki, a wszystkie czytelne są poprawne
    for key in restored:
        assert load_mapping(*key) == written[key]


def _readable(key: tuple[str, str]) -> bool:
    try:
        load_mapping(*key)
    except security.NotFoundError:
        return False
    return True


@pytest.mark.slow
def test_large_store_roundtrip_streams_in_small_memory(sec, tmp_path):
    if shutil.disk_usage(tmp_path).free < NEEDED_FREE_BYTES:
        pytest.skip("Za mało wolnego miejsca na dysku tymczasowym (potrzeba ok. 600 MB).")
    expected = {}
    for i in range(64):
        blob = hashlib.sha256(str(i).encode()).digest() * (1024 * 1024 // 32)
        save_mapping(f"job_{i:012x}", "big", blob)
        expected[f"job_{i:012x}"] = hashlib.sha256(blob).digest()
    backup = tmp_path / "duza.bak"
    tracemalloc.start()
    export_backup(backup, BACKUP_PW)
    _, export_peak = tracemalloc.get_traced_memory()
    tracemalloc.reset_peak()
    target = tmp_path / "duzy_cel"
    import_backup(backup, BACKUP_PW, target)
    _, import_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert backup.stat().st_size > 64 * 1024 * 1024
    assert export_peak < 32 * 1024 * 1024 and import_peak < 32 * 1024 * 1024
    reset()
    configure(target, MASTER)
    for job_id, digest in expected.items():
        assert hashlib.sha256(load_mapping(job_id, "big")).digest() == digest
