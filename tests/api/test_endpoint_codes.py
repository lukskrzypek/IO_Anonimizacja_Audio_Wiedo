"""Kody błędów endpointów A4.1b: 401, 403, 404, 409, 410, 413, 422."""

from __future__ import annotations

import pytest

from tests.api.conftest import (
    AUTHORIZED,
    EDITOR,
    RESTORE_JOB,
    add_job,
    assert_error,
    post_job,
    session_headers,
    set_profile,
)

GOOD = {"type": "face", "start_ms": 0, "end_ms": 100, "bbox": [0.1, 0.1, 0.2, 0.2]}


@pytest.fixture
def headers(client, accounts):
    return session_headers(client, accounts, EDITOR)


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", f"/jobs/{RESTORE_JOB}/detections"),
        ("POST", f"/jobs/{RESTORE_JOB}/detections"),
        ("PATCH", f"/jobs/{RESTORE_JOB}/detections/det_v0001"),
        ("GET", f"/jobs/{RESTORE_JOB}/report"),
        ("POST", f"/jobs/{RESTORE_JOB}/render"),
        ("POST", f"/jobs/{RESTORE_JOB}/preview-link"),
        ("POST", f"/jobs/{RESTORE_JOB}/approve"),
        ("POST", f"/jobs/{RESTORE_JOB}/reject"),
        ("POST", f"/jobs/{RESTORE_JOB}/restore"),
    ],
)
def test_protected_endpoints_require_session_401(client, method, path):
    kwargs = {"json": GOOD} if method in {"POST", "PATCH"} else {}
    if path.endswith("/restore"):
        kwargs = {"json": {"totp_code": "123456"}}
    assert_error(client.request(method, path, **kwargs), 401, "unauthorized")


def test_restore_editor_is_403(client, accounts):
    headers = session_headers(client, accounts, EDITOR)
    accounts.next_step()
    resp = client.post(
        f"/jobs/{RESTORE_JOB}/restore",
        json={"totp_code": accounts.code(EDITOR[0])},
        headers=headers,
    )
    assert_error(resp, 403, "role_denied")


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/jobs/job_ffffffffffff/detections"),
        ("POST", "/jobs/job_ffffffffffff/detections"),
        ("GET", "/jobs/job_ffffffffffff/report"),
        ("POST", "/jobs/job_ffffffffffff/render"),
        ("POST", "/jobs/job_ffffffffffff/approve"),
        ("POST", "/jobs/job_ffffffffffff/reject"),
        ("POST", "/jobs/job_ffffffffffff/preview-link"),
    ],
)
def test_unknown_job_is_404(client, headers, method, path):
    kwargs = {"json": GOOD} if method == "POST" and path.endswith("/detections") else {}
    assert_error(client.request(method, path, headers=headers, **kwargs), 404)


def test_render_and_approve_409_outside_review(client, headers, job_clock):
    queued = add_job(job_clock, status="queued")
    assert_error(client.post(f"/jobs/{queued}/render", headers=headers), 409, "job_not_in_review")
    assert_error(client.post(f"/jobs/{queued}/approve", headers=headers), 409, "job_not_in_review")
    client.post(f"/jobs/{RESTORE_JOB}/approve", headers=headers)
    assert_error(client.post(f"/jobs/{RESTORE_JOB}/approve", headers=headers), 409, "job_finished")
    assert_error(
        client.post(f"/jobs/{RESTORE_JOB}/render", headers=headers), 409, "job_not_in_review"
    )


def test_preview_410_after_logout(client, headers):
    url = client.post(f"/jobs/{RESTORE_JOB}/preview-link", headers=headers).json()["url"]
    client.post("/auth/logout", headers=headers)
    assert_error(client.get(url), 410, "preview_token_expired")


def test_upload_too_large_is_413(client, accounts, sample_mp4):
    set_profile(client, max_upload_bytes=64)
    headers = session_headers(client, accounts, EDITOR)
    assert_error(post_job(client, headers, sample_mp4), 413, "file_too_large")


def test_manual_detection_bad_bbox_is_422(client, headers):
    assert_error(
        client.post(
            f"/jobs/{RESTORE_JOB}/detections",
            json={"type": "face", "start_ms": 0, "end_ms": 10, "bbox": [0.1, 0.1, 0, 0.2]},
            headers=headers,
        ),
        422,
    )


def test_restore_without_mapping_is_409(client, accounts):
    headers = session_headers(client, accounts, AUTHORIZED)
    accounts.next_step()
    resp = client.post(
        f"/jobs/{RESTORE_JOB}/restore",
        json={"totp_code": accounts.code(AUTHORIZED[0])},
        headers=headers,
    )
    assert_error(resp, 409, "restore_no_mapping")


def test_approve_copies_output_and_report(client, headers, data_dir):
    from api import store

    store.JOBS.add_detections(
        RESTORE_JOB,
        [
            __import__("api.schemas", fromlist=["Detection"]).Detection(
                id="det_v0001", type="face", start_ms=0, end_ms=10, bbox=[0.1, 0.1, 0.2, 0.2]
            )
        ],
    )
    assert client.post(f"/jobs/{RESTORE_JOB}/approve", headers=headers).status_code == 200
    published = data_dir / "published" / RESTORE_JOB
    assert (published / "report.json").is_file()
    report = __import__("json").loads((published / "report.json").read_text(encoding="utf-8"))
    assert report["faces"] == 1 and report["anonymized_total"] == 1
    assert any(p.suffix.lower() == ".mp4" for p in published.iterdir() if p.is_file())
    job_dir = store.JOBS.job_dir(RESTORE_JOB)
    assert (job_dir / "output.mp4").is_file()  # reject/approve nie kasuje danych zadania


def test_reject_keeps_job_files(client, headers):
    from api import store

    job_dir = store.JOBS.job_dir(RESTORE_JOB)
    assert client.post(f"/jobs/{RESTORE_JOB}/reject", headers=headers).status_code == 200
    assert job_dir.is_dir()
    assert (job_dir / "job.json").is_file()
