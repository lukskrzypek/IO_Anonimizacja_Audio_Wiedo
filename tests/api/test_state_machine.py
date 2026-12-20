"""Stan zadania: czystość GET, stan z dysku, approve/reject tylko z review, stany końcowe.

Zadania tworzy ATRAPA rekordu (``add_job``), a worker to ``FakeWorker`` z ``conftest``.
"""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

import api.main as api_main
from api import store
from core import jobstate
from tests.api.conftest import EDITOR, RESTORE_JOB, add_job, assert_error, session_headers


@pytest.fixture
def headers(client, accounts):
    return session_headers(client, accounts, EDITOR)


def _status(client, headers, job_id):
    resp = client.get(f"/jobs/{job_id}", headers=headers)
    assert resp.status_code == 200
    return resp.json()


def test_get_is_pure_and_repeatable(client, headers, job_clock):
    # Pomiędzy GET-ami kolejka mogłaby niezależnie zmienić queued na running.
    client.app.state.queue.stop()
    job_id = add_job(job_clock, status="queued")
    before = store.JOBS.snapshot(job_id)
    answers = [_status(client, headers, job_id) for _ in range(10)]
    assert all(a == answers[0] for a in answers)
    assert answers[0]["status"] == "queued" and answers[0]["progress"] == 0
    after = store.JOBS.snapshot(job_id)
    assert after == before  # GET niczego nie zmienia


def test_progress_comes_from_state_file_not_from_time_or_reads(client, headers, job_clock):
    job_id = add_job(job_clock, status="running", progress=40)
    for _ in range(20):  # wiele odczytów i upływ czasu nie posuwają postępu
        job_clock["t"] += 100
        assert _status(client, headers, job_id)["progress"] == 40
    jobstate.update_state(store.JOBS.job_dir(job_id), progress=75)
    assert _status(client, headers, job_id) == {
        "job_id": job_id,
        "status": "running",
        "progress": 75,
        "warnings": ["video_stub"],
        "preview_stale": False,
    }
    jobstate.update_state(store.JOBS.job_dir(job_id), status="review", progress=100)
    assert _status(client, headers, job_id)["status"] == "review"


def test_status_includes_warnings(client, headers, job_clock):
    job_id = add_job(job_clock)
    assert _status(client, headers, job_id)["warnings"] == ["video_stub"]


@pytest.mark.parametrize("action", ["approve", "reject"])
@pytest.mark.parametrize("state", ["queued", "running"])
def test_decision_only_from_review(client, headers, job_clock, action, state):
    job_id = add_job(job_clock, status=state)
    resp = client.post(f"/jobs/{job_id}/{action}", headers=headers)
    assert_error(resp, 409, "job_not_in_review")
    assert _status(client, headers, job_id)["status"] in {"queued", "running"}


def test_approve_then_everything_is_final(client, headers, job_clock):
    job_id = add_job(job_clock)
    resp = client.post(f"/jobs/{job_id}/approve", headers=headers)
    assert resp.status_code == 200 and resp.json()["status"] == "published"
    for action in ("approve", "reject"):
        assert_error(client.post(f"/jobs/{job_id}/{action}", headers=headers), 409, "job_finished")
    job_clock["t"] += 10_000
    assert _status(client, headers, job_id) == {
        "job_id": job_id,
        "status": "published",
        "progress": 100,
        "warnings": ["video_stub"],
        "preview_stale": False,
    }


def test_reject_then_everything_is_final(client, headers, job_clock):
    job_id = add_job(job_clock)
    resp = client.post(f"/jobs/{job_id}/reject", headers=headers)
    assert resp.status_code == 200 and resp.json()["status"] == "rejected"
    for action in ("approve", "reject"):
        assert_error(client.post(f"/jobs/{job_id}/{action}", headers=headers), 409, "job_finished")
    assert _status(client, headers, job_id)["status"] == "rejected"


@pytest.mark.parametrize(("action", "status"), [("approve", "published"), ("reject", "rejected")])
def test_decision_survives_restart(accounts, monkeypatch, worker, action, status):
    directory = store.JOBS.job_dir(RESTORE_JOB)
    with TestClient(api_main.app) as client:
        headers = session_headers(client, accounts, EDITOR)
        assert client.post(f"/jobs/{RESTORE_JOB}/{action}", headers=headers).status_code == 200
    assert not store.JOBS.mark_running(RESTORE_JOB)  # spóźniona próba wznowienia przez kolejkę
    assert jobstate.read_state(directory)["status"] == status
    assert "final_state" not in jobstate.read_json(directory / jobstate.JOB_FILE)
    monkeypatch.setattr(api_main, "JOBS", store.JobStore())
    accounts.next_step()
    with TestClient(api_main.app) as restarted:
        headers = session_headers(restarted, accounts, EDITOR)
        assert _status(restarted, headers, RESTORE_JOB)["status"] == status
        assert restarted.get("/jobs", headers=headers).json()[0]["status"] == status
    assert not worker.calls


@pytest.mark.parametrize("status", ["published", "rejected"])
def test_migrate_legacy_decision_on_restart(status):
    directory = store.JOBS.job_dir(RESTORE_JOB)
    path = directory / jobstate.JOB_FILE
    jobstate.atomic_write_json(path, {**jobstate.read_json(path), "final_state": status})
    store.JOBS.recover_after_restart()
    assert jobstate.read_state(directory)["status"] == status
    assert "final_state" not in jobstate.read_json(path)


def test_early_approve_does_not_revert_later(client, headers, job_clock):
    """Regresja z przeglądu: approve przed review nie może zostać cofnięty ani nadpisany."""
    job_id = add_job(job_clock, status="running", progress=50)
    assert client.post(f"/jobs/{job_id}/approve", headers=headers).status_code == 409
    jobstate.update_state(store.JOBS.job_dir(job_id), status="review", progress=100)
    assert client.post(f"/jobs/{job_id}/approve", headers=headers).status_code == 200
    for _ in range(5):
        assert _status(client, headers, job_id)["status"] == "published"


@pytest.mark.parametrize("path", ["approve", "reject"])
def test_unknown_job_is_404(client, headers, path):
    assert_error(client.post(f"/jobs/job_ffffffffffff/{path}", headers=headers), 404)


def test_two_jobs_have_independent_state(client, headers, job_clock):
    a = add_job(job_clock)
    b = add_job(job_clock)
    client.post(f"/jobs/{a}/approve", headers=headers)
    assert _status(client, headers, a)["status"] == "published"
    assert _status(client, headers, b)["status"] == "review"
    assert re.match(r"^job_[0-9a-f]{12}$", a) and a != b


def test_concurrent_approve_and_reject_have_exactly_one_winner(job_clock):
    job_id = add_job(job_clock)

    def decide(target: str) -> str:
        try:
            store.JOBS.finish(job_id, target)
        except Exception as exc:
            return "conflict" if getattr(exc, "status_code", None) == 409 else "error"
        return "ok"

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(decide, ["published", "rejected"] * 8))
    assert results.count("ok") == 1
    assert results.count("conflict") == 15
    assert store.JOBS.status(job_id)[0] in {"published", "rejected"}
