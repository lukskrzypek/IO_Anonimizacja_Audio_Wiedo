"""POST /jobs -> kolejka -> status z dysku (worker to ATRAPA ``FakeWorker`` z ``conftest``).

Sprawdza kontrakt HTTP: status, postęp, warnings, komunikat błędu po polsku, jedno zadanie naraz
i wznowienie po restarcie. Prawdziwy pipeline w podprocesie: ``test_e2e_job.py``.
"""

from __future__ import annotations

import threading
import time

import pytest
from fastapi.testclient import TestClient

import api.main as api_main
from api import store
from tests.api.conftest import (
    EDITOR,
    add_job,
    needs_ffmpeg,
    post_job,
    session_headers,
    wait_for_status,
)

pytestmark = needs_ffmpeg


@pytest.fixture
def headers(client, accounts):
    return session_headers(client, accounts, EDITOR)


@pytest.fixture
def big_limit(client):
    from tests.api.conftest import set_profile

    set_profile(client, max_upload_bytes=50 * 1024 * 1024)


def _upload(client, headers, sample_mp4, name="reportaz.mp4") -> str:
    resp = post_job(client, headers, sample_mp4, filename=name)
    assert resp.status_code == 200, resp.text
    return resp.json()["job_id"]


def test_upload_creates_queued_record_on_disk_and_worker_gets_it(
    client, headers, big_limit, sample_mp4, worker, data_dir
):
    job_id = _upload(client, headers, sample_mp4)
    body = wait_for_status(client, headers, job_id, "running")
    assert body["progress"] == 0 and body["preview_stale"] is False
    assert "message_pl" not in body
    names = {p.name for p in (data_dir / "jobs" / job_id).iterdir()}
    assert {"input.mp4", "job.json", "state.json"} <= names
    assert worker.calls == [job_id]


def test_second_upload_waits_in_queued_until_first_finishes(
    client, headers, big_limit, sample_mp4, worker
):
    worker.mode = "done"
    worker.gate = threading.Event()
    first = _upload(client, headers, sample_mp4, "pierwszy.mp4")
    wait_for_status(client, headers, first, "running")
    second = _upload(client, headers, sample_mp4, "drugi.mp4")
    time.sleep(0.2)
    assert client.get(f"/jobs/{second}", headers=headers).json()["status"] == "queued"
    assert worker.calls == [first]  # jedno zadanie naraz
    worker.gate.set()
    wait_for_status(client, headers, first, "review")
    wait_for_status(client, headers, second, "review")
    assert worker.calls == [first, second]


def test_review_has_warnings_and_real_detections_endpoint(
    client, headers, big_limit, sample_mp4, worker
):
    worker.mode = "done"
    job_id = _upload(client, headers, sample_mp4)
    body = wait_for_status(client, headers, job_id, "review")
    assert body["progress"] == 100 and body["warnings"] == ["video_stub"]
    dets = client.get(f"/jobs/{job_id}/detections", headers=headers).json()
    assert [d["id"] for d in dets] == ["det_v0001"]
    report = client.get(f"/jobs/{job_id}/report", headers=headers).json()
    assert report["faces"] == 1 and report["file"] == "reportaz.mp4"


def test_worker_error_is_status_error_with_polish_message_and_no_stack(
    client, headers, big_limit, sample_mp4, worker
):
    worker.mode = "error"
    job_id = _upload(client, headers, sample_mp4)
    body = wait_for_status(client, headers, job_id, "error")
    assert body["message_pl"] == "Nie udało się przetworzyć obrazu."
    assert "Traceback" not in str(body)
    # stan końcowy: nie da się zatwierdzić ani wyrenderować
    assert client.post(f"/jobs/{job_id}/approve", headers=headers).status_code == 409
    assert client.post(f"/jobs/{job_id}/render", headers=headers).status_code == 409


def test_worker_crash_gives_error_and_queue_continues(
    client, headers, big_limit, sample_mp4, worker
):
    worker.mode = "crash"
    first = _upload(client, headers, sample_mp4)
    body = wait_for_status(client, headers, first, "error")
    assert "przerwane" in body["message_pl"]
    worker.mode = "done"
    second = _upload(client, headers, sample_mp4)
    wait_for_status(client, headers, second, "review")


def test_errors_are_final_and_not_requeued_on_next_poll(client, headers, job_clock):
    job_id = add_job(job_clock, status="error")
    for _ in range(3):
        assert client.get(f"/jobs/{job_id}", headers=headers).json()["status"] == "error"


def test_restart_marks_running_as_error_and_resumes_queued(data_dir, accounts, worker, job_clock):
    """Zadania zapisane na dysku przed startem serwera (lifespan = restart)."""
    from core import jobstate

    running = add_job(job_clock, status="running", age=300)
    older = add_job(job_clock, status="queued", age=200)
    newer = add_job(job_clock, status="queued", age=100)
    for job_id in (older, newer):
        (store.JOBS.job_dir(job_id) / "input.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom")
    worker.mode = "done"
    with TestClient(api_main.app, raise_server_exceptions=False) as client:
        headers = session_headers(client, accounts, EDITOR)
        wait_for_status(client, headers, older, "review")
        wait_for_status(client, headers, newer, "review")
        interrupted = client.get(f"/jobs/{running}", headers=headers).json()
    assert interrupted["status"] == "error" and interrupted["message_pl"] == "Przerwano."
    assert worker.calls == [older, newer]  # w kolejności created_at, po jednym
    assert jobstate.read_state(store.JOBS.job_dir(running))["status"] == "error"
