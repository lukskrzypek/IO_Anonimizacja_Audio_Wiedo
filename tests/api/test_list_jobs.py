"""CONTRACTS v0.7: wspólna lista zadań, tylko publiczne pola."""

from api import store
from core import jobstate
from tests.api.conftest import (
    AUTHORIZED,
    EDITOR,
    RESTORE_JOB,
    add_job,
    assert_error,
    post_job,
    session_headers,
    set_profile,
    wait_for_status,
)


def test_list_jobs_requires_session(client):
    assert_error(client.get("/jobs"), 401, "unauthorized")


def test_list_jobs_order_filter_and_limit(client, accounts, job_clock):
    headers = session_headers(client, accounts, EDITOR)
    middle = add_job(job_clock, age=50)
    newest = add_job(job_clock, age=1, status="error")
    ids = [j["job_id"] for j in client.get("/jobs", headers=headers).json()]
    assert ids == [newest, middle, RESTORE_JOB]
    filtered = client.get("/jobs?status=review&limit=1", headers=headers)
    assert [j["job_id"] for j in filtered.json()] == [middle]
    assert client.get("/jobs?status=published", headers=headers).json() == []
    for query in ("limit=0", "limit=101", "status=manual"):
        assert_error(client.get(f"/jobs?{query}", headers=headers), 422, "validation_error")


def test_list_jobs_default_and_max_limit(client, accounts, job_clock):
    headers = session_headers(client, accounts, EDITOR)
    for age in range(100):
        add_job(job_clock, age=age)
    assert len(client.get("/jobs", headers=headers).json()) == 50
    assert len(client.get("/jobs?limit=100", headers=headers).json()) == 100


def test_list_jobs_shared_html_as_text_and_no_paths(client, accounts, sample_mp4, worker):
    editor = session_headers(client, accounts, EDITOR)
    other = session_headers(client, accounts, AUTHORIZED)
    name = "<img src=x onerror=alert(1)>.mp4"
    set_profile(client, max_upload_bytes=50 * 1024 * 1024)
    worker.mode = "done"
    created = post_job(
        client,
        editor,
        sample_mp4,
        filename=f"private/folder/{name}",
        config={"scope": ["face"], "language": "en"},
    )
    assert created.status_code == 200, created.text
    job_id = created.json()["job_id"]
    wait_for_status(client, editor, job_id, "review")
    directory = store.JOBS.job_dir(job_id)
    jobstate.update_state(
        directory,
        output=str(directory / "output.mp4"),
        warnings=["video_stub", "private/folder/file"],
    )
    response = client.get("/jobs", headers=other)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    job = response.json()[0]
    assert job == {
        "job_id": job_id,
        "display_name": name,
        "status": "review",
        "progress": 100,
        "created_at": 1000.0,
        "updated_at": job["updated_at"],
        "language": "en",
        "scope": ["face"],
        "warnings": ["video_stub"],
        "preview_stale": False,
    }
    assert job["updated_at"] >= job["created_at"]
    assert "private" not in response.text and "output.mp4" not in response.text
    manual = client.post(
        f"/jobs/{job_id}/detections",
        headers=editor,
        json={"type": "face", "start_ms": 0, "end_ms": 100, "bbox": [0.1, 0.1, 0.2, 0.2]},
    )
    assert manual.status_code == 200
    updated = client.get("/jobs", headers=other).json()[0]
    assert updated["preview_stale"] is True
    assert updated["updated_at"] >= job["updated_at"]
