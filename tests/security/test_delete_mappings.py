"""delete_mappings: usuwanie mapowań zadania, idempotencja, walidacja, współbieżność."""

from __future__ import annotations

import os
import sqlite3
import threading

import pytest

from security import (
    ConfigError,
    NotFoundError,
    delete_mappings,
    load_mapping,
    read_audit,
    reset,
    save_mapping,
    verify_audit_chain,
)
from security import store as store_mod

JOB = "job_0123456789ab"
OTHER = "job_ba9876543210"
CLEAN_NAMES = {"security.db", "audit.anchor", "master.salt", "master.check", "rotation.lock"}


def fill(job_id: str, n: int, prefix: str = "d") -> dict[str, bytes]:
    data = {f"{prefix}{i}": os.urandom(64) for i in range(n)}
    for det_id, blob in data.items():
        save_mapping(job_id, det_id, blob)
    return data


def count_rows(sec, job_id: str) -> int:
    conn = sqlite3.connect(sec / "security.db")
    try:
        return conn.execute("SELECT COUNT(*) FROM mappings WHERE job_id=?", (job_id,)).fetchone()[0]
    finally:
        conn.close()


def events(name: str = "mappings_deleted") -> list[dict]:
    return [r for r in read_audit() if r["event"] == name]


def test_deletes_all_mappings_of_the_job_and_returns_count(sec):
    fill(JOB, 5)
    assert delete_mappings(JOB) == 5
    for i in range(5):
        with pytest.raises(NotFoundError):
            load_mapping(JOB, f"d{i}")
    assert count_rows(sec, JOB) == 0


def test_other_jobs_are_untouched_even_with_same_det_ids(sec):
    fill(JOB, 3)
    other = fill(OTHER, 3)  # te same det_id
    similar = fill("job_0123456789ac", 2)  # podobny identyfikator
    assert delete_mappings(JOB) == 3
    for det_id, blob in other.items():
        assert load_mapping(OTHER, det_id) == blob
    for det_id, blob in similar.items():
        assert load_mapping("job_0123456789ac", det_id) == blob


def test_is_idempotent_and_unknown_job_returns_zero(sec):
    fill(JOB, 2)
    assert delete_mappings(JOB) == 2
    assert delete_mappings(JOB) == 0
    assert delete_mappings(OTHER) == 0
    assert len(events()) == 3  # każde wywołanie jest w audycie


def test_audit_entry_has_job_id_and_count_but_no_content(sec):
    data = fill(JOB, 2)
    delete_mappings(JOB)
    (entry,) = events()
    assert entry["job_id"] == JOB and entry["user_ref"] == "system"
    assert entry["details"] == '{"count":2}'
    for blob in data.values():
        assert blob.hex() not in entry["details"]
    assert verify_audit_chain()


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "..",
        "../job_0123456789ab",
        "..\\..\\x",
        "job_0123456789ab/..",
        "job_0123456789ab\n",
        "job_0123456789ab\x00",
        "job_0123456789\x01b",
        "job_0123456789ab ",
        " job_0123456789ab",
        "JOB_0123456789AB",
        "job_0123456789a",
        "job_0123456789abc",
        "job_０１２３４５６７８９ａｂ",
        "job_%",
        "job_____________",
        "x' OR '1'='1",
        "job_0123456789ab'; DROP TABLE mappings;--",
        None,
        5,
        b"job_0123456789ab",
        ["job_0123456789ab"],
    ],
)
def test_invalid_job_id_is_rejected_without_any_change(sec, bad):
    fill(JOB, 2)
    before_audit = len(read_audit())
    with pytest.raises(ValueError):
        delete_mappings(bad)  # type: ignore[arg-type]
    assert count_rows(sec, JOB) == 2
    assert len(read_audit()) == before_audit


def test_requires_configured_module(sec):
    reset()
    with pytest.raises(ConfigError):
        delete_mappings(JOB)


def test_failed_audit_rolls_back_the_deletion(sec, monkeypatch):
    fill(JOB, 3)
    before_audit = len(read_audit())

    def boom(*_a, **_k):
        raise RuntimeError("audyt niedostępny")

    monkeypatch.setattr(store_mod, "append", boom)
    with pytest.raises(RuntimeError):
        delete_mappings(JOB)
    monkeypatch.undo()
    assert count_rows(sec, JOB) == 3
    assert len(read_audit()) == before_audit
    assert delete_mappings(JOB) == 3


def test_leaves_no_traces_in_files_or_database_pages(sec):
    saved = fill(JOB, 3)
    conn = sqlite3.connect(sec / "security.db")
    blobs = [r[0] for r in conn.execute("SELECT blob FROM mappings WHERE job_id=?", (JOB,))]
    conn.close()
    assert len(blobs) == 3 and all(blob in (sec / "security.db").read_bytes() for blob in blobs)
    delete_mappings(JOB)
    raw = (sec / "security.db").read_bytes()
    for blob in blobs:
        assert blob[:48] not in raw  # zaszyfrowane dane zniknęły także z wolnych stron
    assert {p.name for p in sec.iterdir()} == CLEAN_NAMES
    assert saved  # (dane testowe użyte)


def test_parallel_deletes_remove_each_row_exactly_once(sec):
    fill(JOB, 50)
    fill(OTHER, 5)
    barrier = threading.Barrier(8)
    results: list[object] = [None] * 8

    def work(i):
        barrier.wait()
        try:
            results[i] = delete_mappings(JOB)
        except Exception as exc:  # noqa: BLE001
            results[i] = exc

    threads = [threading.Thread(target=work, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    assert all(isinstance(r, int) for r in results), results
    assert sum(results) == 50  # type: ignore[arg-type]
    assert count_rows(sec, OTHER) == 5 and count_rows(sec, JOB) == 0
    assert verify_audit_chain()


def test_parallel_delete_and_write_counts_every_row_exactly_once(sec):
    stop = threading.Event()
    saved: list[str] = []
    deleted: list[int] = []
    errors: list[BaseException] = []

    def writer(tag: str):
        i = 0
        while not stop.is_set():
            det_id = f"{tag}{i}"  # unikalne pary: nic nie jest nadpisywane
            try:
                save_mapping(JOB, det_id, b"x" * 32)
                saved.append(det_id)
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)
                return
            i += 1

    def deleter():
        while not stop.is_set():
            try:
                deleted.append(delete_mappings(JOB))
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)
                return

    threads = [threading.Thread(target=writer, args=(t,)) for t in ("a", "b")]
    threads += [threading.Thread(target=deleter) for _ in range(2)]
    for t in threads:
        t.start()
    threading.Event().wait(1.5)
    stop.set()
    for t in threads:
        t.join(timeout=60)
    assert errors == []
    deleted.append(delete_mappings(JOB))  # reszta po zatrzymaniu pisarzy
    assert saved
    assert sum(deleted) == len(saved)  # każdy zapis usunięty dokładnie raz
    assert count_rows(sec, JOB) == 0
    assert verify_audit_chain()
