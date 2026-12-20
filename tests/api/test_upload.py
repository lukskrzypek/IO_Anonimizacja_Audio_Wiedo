"""POST /jobs: limit, format, sygnatura, nazwa pliku, prawdziwa próbka, wyścig, logi."""

from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from api import store
from api.uploads import check_signature, sanitize_name
from tests.api.conftest import (
    EDITOR,
    FAKE_MP3,
    FAKE_MP4,
    RESTORE_JOB,
    assert_error,
    needs_ffmpeg,
    post_job,
    session_headers,
    set_profile,
    wait_for_status,
)

JOB_RE = re.compile(r"^job_[0-9a-f]{12}$")


def _job_ids() -> set[str]:
    return {j.job_id for j in store.JOBS.snapshots()}


def _files(root: Path) -> list[Path]:
    """Pliki w katalogu danych poza zadaniem startowym RESTORE_JOB (tworzy je conftest)."""
    return [
        p
        for p in root.rglob("*")
        if p.is_file() and RESTORE_JOB not in p.parts and p.suffix != ".tmp"  # .tmp: zapis w toku
    ]


# --- limit ---------------------------------------------------------------------------
@pytest.mark.parametrize("size", [256 * 1024 + 1, 600 * 1024, 3 * 1024 * 1024])
def test_too_large_upload_is_413_and_leaves_nothing(client, accounts, tmp_path, size):
    headers = session_headers(client, accounts, EDITOR)
    content = b"\x00\x00\x00\x18ftypisom" + b"\x00" * size
    resp = post_job(client, headers, content)
    assert_error(resp, 413, "file_too_large")
    assert _files(tmp_path / "apidata") == []
    assert _job_ids() == {RESTORE_JOB}


def test_limit_is_enforced_while_writing(client, accounts, tmp_path, monkeypatch):
    """Bez nagłówka Content-Length i tak przerywamy w trakcie zapisu, nie po nim."""
    from api import uploads

    written: list[int] = []
    original = uploads._Collector.on_part_data

    def spy(self, data, start, end):
        original(self, data, start, end)
        written.append(self.result.size)

    monkeypatch.setattr(uploads._Collector, "on_part_data", spy)
    set_profile(client, max_upload_bytes=1000)
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(client, headers, b"\x00\x00\x00\x18ftypisom" + b"\x00" * 100_000)
    assert_error(resp, 413, "file_too_large")
    assert max(written, default=0) <= 1000 + 1


# --- format i sygnatura --------------------------------------------------------------
@pytest.mark.parametrize(
    "filename", ["film.mkv", "film.webm", "film.wav", "film", "film.json", ".mp4x", "mp4"]
)
def test_only_mp4_mov_mp3_are_accepted(client, accounts, tmp_path, filename):
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(client, headers, FAKE_MP4, filename=filename)
    assert_error(resp, 422, "format_unsupported")
    assert _files(tmp_path / "apidata") == []


def test_text_file_named_mp4_is_rejected(client, accounts, tmp_path):
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(client, headers, b"to jest tekst, nie film\n" * 50)
    assert_error(resp, 422, "format_unsupported")
    assert _files(tmp_path / "apidata") == []


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("a.mp4", b"\x1a\x45\xdf\xa3" + b"\x00" * 100),  # kontener Matroska
        ("a.mp4", FAKE_MP3),
        ("a.mov", b"RIFF\x00\x00\x00\x00WAVEfmt " + b"\x00" * 50),
        ("a.mp3", FAKE_MP4),
        ("a.mp3", b"nie audio" * 20),
    ],
)
def test_wrong_container_signature_is_rejected(client, accounts, tmp_path, filename, content):
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(client, headers, content, filename=filename)
    assert_error(resp, 422, "format_unsupported")
    assert _files(tmp_path / "apidata") == []


def test_signature_accepts_mpeg_frame_and_id3(tmp_path):
    frame = tmp_path / "a.mp3"
    frame.write_bytes(b"\xff\xfb\x90\x00" + b"\x00" * 20)
    check_signature(frame, ".mp3")
    frame.write_bytes(FAKE_MP3)
    check_signature(frame, ".mp3")


def test_valid_signature_but_not_media_fails_validate_media_and_cleans_up(
    client, accounts, tmp_path
):
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(client, headers, FAKE_MP4)
    assert_error(resp, 422)
    assert resp.json()["code"] not in {"internal_error", "file_too_large"}
    assert _files(tmp_path / "apidata") == []
    assert _job_ids() == {RESTORE_JOB}


def test_validate_media_runs_in_a_thread(client, accounts, monkeypatch):
    import threading

    import api.main as api_main
    from core.errors import ValidationError

    seen: list[int] = []

    def fake(path):
        seen.append(threading.get_ident())
        raise ValidationError("duration_too_long", "Materiał jest dłuższy niż 30 minut.")

    monkeypatch.setattr(api_main, "validate_media", fake)
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(client, headers, FAKE_MP4)
    assert_error(resp, 422, "duration_too_long")
    assert seen and seen[0] != threading.get_ident()


# --- nazwa pliku ---------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("..\\..\\x.mp4", "x.mp4"),
        ("../../etc/x.mp4", "x.mp4"),
        ("C:\\Windows\\x.MP4", "x.MP4"),
        ("a\x07b\n\x00.mp4", "ab.mp4"),
        ("  spacje.mov  ", "spacje.mov"),
    ],
)
def test_sanitize_name(raw, expected):
    name, ext = sanitize_name(raw)
    assert name == expected
    assert ext == Path(expected).suffix.lower()


def test_sanitize_name_limits_length():
    name, _ = sanitize_name("a" * 500 + ".mp3")
    assert len(name) <= 120 and name.endswith(".mp3")


@needs_ffmpeg
@pytest.mark.parametrize(
    "filename", ["..\\..\\x.mp4", "../../x.mp4", "..\\..\\..\\..\\Windows\\x.mp4"]
)
def test_traversal_name_stays_inside_job_dir(client, accounts, tmp_path, sample_mp4, filename):
    set_profile(client, max_upload_bytes=50 * 1024 * 1024)
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(client, headers, sample_mp4, filename=filename)
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["job_id"]
    data = tmp_path / "apidata"
    outside_security = [p for p in _files(tmp_path) if p.relative_to(tmp_path).parts[0] != "data"]
    assert sorted(p.relative_to(tmp_path).as_posix() for p in outside_security) == sorted(
        f"apidata/jobs/{job_id}/{name}"
        for name in ("input.mp4", "job.json", "state.json", "detections.json")
    )
    assert all(data / "jobs" / job_id in p.parents for p in _files(data))
    report = client.get(f"/jobs/{job_id}/report", headers=headers).json()
    assert (
        report["file"].endswith("x.mp4")
        and "\\" not in report["file"]
        and "/" not in report["file"]
    )
    assert not list(tmp_path.parent.glob("x.mp4"))


# --- prawdziwa próbka ----------------------------------------------------------------
@needs_ffmpeg
def test_real_sample_is_accepted_and_has_warnings(client, accounts, tmp_path, sample_mp4, worker):
    worker.mode = "done"  # ATRAPA workera: zapisuje review i ostrzeżenia atrap
    set_profile(client, max_upload_bytes=50 * 1024 * 1024)
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(client, headers, sample_mp4, filename="reportaz.mp4")
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["job_id"]
    assert JOB_RE.match(job_id)
    status = wait_for_status(client, headers, job_id, "review")
    assert status["warnings"], "atrapy muszą dawać warnings (AGENTS: tryb stabilizacji)"
    assert "video_stub" in status["warnings"] or "plates_inactive" in status["warnings"]
    assert (tmp_path / "apidata" / "jobs" / job_id / "input.mp4").is_file()
    assert _files(tmp_path / "apidata" / "tmp") == []


@needs_ffmpeg
def test_valid_reporter_photo_is_accepted(client, accounts, tmp_path, sample_mp4):
    (tmp_path / "photos" / "reporter.jpg").write_bytes(b"x")
    set_profile(client, max_upload_bytes=50 * 1024 * 1024)
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(
        client,
        headers,
        sample_mp4,
        config={"scope": ["face", "audio"], "reporter_photos": ["reporter.jpg"]},
    )
    assert resp.status_code == 200, resp.text


# --- wyścig --------------------------------------------------------------------------
@needs_ffmpeg
def test_two_concurrent_uploads_do_not_overwrite_each_other(client, accounts, tmp_path, sample_mp4):
    set_profile(client, max_upload_bytes=50 * 1024 * 1024)
    headers = session_headers(client, accounts, EDITOR)

    def send(name: str) -> tuple[int, dict]:
        resp = post_job(client, headers, sample_mp4, filename=name)
        return resp.status_code, resp.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(send, ["pierwszy.mp4", "drugi.mp4"]))
    assert [code for code, _ in results] == [200, 200]
    ids = [body["job_id"] for _, body in results]
    assert len(set(ids)) == 2
    names = {client.get(f"/jobs/{i}/report", headers=headers).json()["file"] for i in ids}
    assert names == {"pierwszy.mp4", "drugi.mp4"}
    for job_id in ids:
        assert (tmp_path / "apidata" / "jobs" / job_id / "input.mp4").stat().st_size == len(
            sample_mp4
        )


def test_reserved_ids_are_unique_under_threads():
    def many(_: int) -> list[str]:
        return [store.JOBS.reserve_id() for _ in range(100)]

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = [i for chunk in pool.map(many, range(8)) for i in chunk]
    assert len(set(ids)) == 800
    assert all(JOB_RE.match(i) for i in ids)
    for i in ids:
        store.JOBS.release_id(i)


# --- logi ----------------------------------------------------------------------------
def test_logs_have_no_file_names_or_content(client, accounts, caplog):
    caplog.set_level(logging.DEBUG)
    headers = session_headers(client, accounts, EDITOR)
    marker = b"TAJNA-TRESC-PLIKU"
    resp = post_job(client, headers, FAKE_MP4 + marker, filename="Jan_Kowalski_wywiad.mp4")
    assert resp.status_code == 422
    resp = post_job(client, headers, b"\x00" * 400_000, filename="Anna_Nowak.mp4")
    assert resp.status_code == 413
    text = caplog.text
    for secret in ("Kowalski", "Nowak", "TAJNA", "wywiad"):
        assert secret not in text
    assert "Traceback" not in text
