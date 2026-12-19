"""Skrypty demo: nagrania, wznowienie, zegar, poświadczenia (bez pełnego pipeline)."""

from __future__ import annotations

from pathlib import Path

import demo_check
import demo_common as dc
import pytest


def test_find_recording_picks_mp4(tmp_path: Path) -> None:
    (tmp_path / "video1.mp4").write_bytes(b"x")
    (tmp_path / "video1.txt").write_text("no", encoding="utf-8")
    found = dc.find_recording("video1", tmp_path)
    assert found is not None
    assert found.name == "video1.mp4"
    assert dc.find_recording("video2", tmp_path) is None


def test_resume_action_covers_states() -> None:
    assert dc.resume_action(None) == "upload"
    assert dc.resume_action("review") == "skip"
    assert dc.resume_action("queued") == "wait"
    assert dc.resume_action("running") == "wait"
    assert dc.resume_action("error") == "retry"
    assert dc.resume_action("published") == "skip"


def test_clock_skew_thresholds() -> None:
    assert dc.classify_clock_skew(0.4)[0] == "OK"
    assert dc.classify_clock_skew(8.0)[0] == "UWAGA"
    assert dc.classify_clock_skew(-25.0)[0] == "BRAK"
    assert dc.classify_clock_skew(None)[0] == "UWAGA"


def test_credentials_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "demo_credentials.json"
    data = {
        "master_passphrase": "x" * 20,
        "users": {
            "editor": {"role": "editor", "password": "a" * 16, "totp_secret": "SECRET"},
            "authorized": {"role": "authorized", "password": "b" * 16, "totp_secret": "SECRET2"},
        },
    }
    dc.save_credentials(data, path)
    loaded = dc.load_credentials(path)
    assert loaded is not None
    assert loaded["users"]["editor"]["password"] == "a" * 16
    assert dc.load_credentials(tmp_path / "missing.json") is None


def test_otpauth_uri_contains_issuer_and_secret() -> None:
    uri = dc.otpauth_uri("editor", "MFRGGZDFMZTWQ2LK")
    assert uri.startswith("otpauth://totp/")
    assert "secret=MFRGGZDFMZTWQ2LK" in uri
    assert "issuer=ReportersWatch" in uri


def test_list_disk_jobs_reads_state(tmp_path: Path) -> None:
    job = tmp_path / "jobs" / "job_abc123def456"
    job.mkdir(parents=True)
    (job / "state.json").write_text(
        '{"status": "review", "progress": 100, "warnings": []}', encoding="utf-8"
    )
    (job / "job.json").write_text('{"display_name": "video1.mp4"}', encoding="utf-8")
    items = dc.list_disk_jobs(tmp_path)
    assert items == [
        {
            "job_id": "job_abc123def456",
            "status": "review",
            "progress": 100,
            "display_name": "video1.mp4",
        }
    ]


def test_jobs_index_roundtrip(tmp_path: Path) -> None:
    path = tmp_path / "demo_jobs.json"
    dc.save_jobs_index({"jobs": {"video1": {"job_id": "job_abc123def456"}}}, path)
    loaded = dc.load_jobs_index(path)
    assert loaded["jobs"]["video1"]["job_id"] == "job_abc123def456"


def test_demo_check_missing_recording_is_brak(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        demo_check, "find_demo_recordings", lambda: {"video1": None, "video2": None}
    )
    monkeypatch.setattr(demo_check, "live_clip_path", lambda: tmp_path / "brak.mp4")
    checks = demo_check.check_recordings()
    statuses = {c.name: c.status for c in checks}
    assert statuses["nagranie video1"] == "BRAK"
    assert statuses["nagranie video2"] == "BRAK"
    assert any(c.fix for c in checks if c.status == "BRAK")


def test_password_and_passphrase_lengths() -> None:
    assert len(dc.random_secret(dc.PASSWORD_LEN)) >= 10
    assert len(dc.random_secret(dc.PASSPHRASE_LEN)) >= 10
