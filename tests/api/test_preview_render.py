"""CONTRACTS v0.4 pkt b-d: podgląd z tokenem (Range, 409, 410, 403), render, preview_stale."""

from __future__ import annotations

import logging

import pytest

from api.middleware import PreviewPathMaskFilter
from tests.api.conftest import (
    AUTHORIZED,
    EDITOR,
    RESTORE_JOB,
    SAMPLE_PREVIEW,
    add_job,
    assert_error,
    auth_header,
    session_headers,
    wait_for_status,
)

SAMPLE = SAMPLE_PREVIEW
pytestmark = pytest.mark.skipif(not SAMPLE.is_file(), reason="brak data/samples/sample_720p.mp4")


@pytest.fixture
def headers(client, accounts) -> dict[str, str]:
    return session_headers(client, accounts, EDITOR)


def _link(client, headers, job_id: str = RESTORE_JOB) -> str:
    resp = client.post(f"/jobs/{job_id}/preview-link", headers=headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["expires_in"] == 300
    assert body["url"].startswith("/preview/")
    return body["url"]


def _manual(client, headers, job_id: str = RESTORE_JOB) -> dict:
    resp = client.post(
        f"/jobs/{job_id}/detections",
        json={"type": "face", "start_ms": 0, "end_ms": 100, "bbox": [0.1, 0.1, 0.2, 0.2]},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _job_output(job_id: str = RESTORE_JOB):
    from api import store

    path = store.JOBS.job_dir(job_id) / "output.mp4"
    assert path.is_file()
    return path


# --- podgląd ---------------------------------------------------------------------------
def test_preview_serves_full_file_without_authorization_header(client, headers):
    url = _link(client, headers)
    resp = client.get(url)  # bez Authorization, jak <video>
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "video/mp4"
    assert resp.headers["accept-ranges"] == "bytes"
    assert resp.content == _job_output().read_bytes()
    assert "media-src 'self'" in resp.headers["content-security-policy"]


def test_preview_range_returns_206(client, headers):
    data = _job_output().read_bytes()
    url = _link(client, headers)
    resp = client.get(url, headers={"Range": "bytes=10-99"})
    assert resp.status_code == 206
    assert resp.headers["content-range"] == f"bytes 10-99/{len(data)}"
    assert resp.content == data[10:100]
    tail = client.get(url, headers={"Range": "bytes=-50"})
    assert tail.status_code == 206 and tail.content == data[-50:]
    open_end = client.get(url, headers={"Range": f"bytes={len(data) - 5}-"})
    assert open_end.status_code == 206 and open_end.content == data[-5:]


def test_preview_range_out_of_file_is_416(client, headers):
    url = _link(client, headers)
    size = _job_output().stat().st_size
    resp = client.get(url, headers={"Range": f"bytes={size + 10}-"})
    assert_error(resp, 416, "range_not_satisfiable")
    assert resp.headers["content-range"] == f"bytes */{size}"


def test_preview_prefers_pipeline_output(client, headers, tmp_path, job_clock):
    out = tmp_path / "wynik.mp4"
    out.write_bytes(b"\x00\x00\x00\x18ftypisomWYNIK")
    job_id = add_job(job_clock, output_path=out)
    url = _link(client, headers, job_id)
    assert client.get(url).content == out.read_bytes()


def test_preview_409_when_job_not_review_or_published(client, headers, job_clock):
    queued = add_job(job_clock, status="queued")
    url = _link(client, headers, queued)
    body = assert_error(client.get(url), 409, "preview_unavailable")
    assert body["message_pl"]
    url2 = _link(client, headers)
    assert client.get(url2).status_code == 200
    client.post(f"/jobs/{RESTORE_JOB}/reject", headers=headers)
    assert_error(client.get(url2), 409, "preview_unavailable")


def test_preview_available_after_publish(client, headers):
    url = _link(client, headers)
    assert client.post(f"/jobs/{RESTORE_JOB}/approve", headers=headers).status_code == 200
    assert client.get(url).status_code == 200


def test_preview_missing_file_is_404(client, headers, job_clock):
    job_id = add_job(job_clock)  # review bez pliku wynikowego
    url = _link(client, headers, job_id)
    assert_error(client.get(url), 404, "preview_file_missing")


def test_preview_410_after_expiry(client, headers, job_clock):
    url = _link(client, headers)
    job_clock["t"] += 299
    assert client.get(url).status_code == 200
    job_clock["t"] += 2
    assert_error(client.get(url), 410, "preview_token_expired")


def test_preview_tampered_or_unknown_token_is_403(client, headers):
    url = _link(client, headers)
    ident, _, sig = url.removeprefix("/preview/").partition(".")
    bad_sig = ident + "." + ("0" * len(sig))
    for bad in (bad_sig, ident, "x.y", ident + "." + sig[::-1]):
        assert_error(client.get(f"/preview/{bad}"), 403, "preview_token_invalid")


def test_token_is_bound_to_its_own_job(client, headers, job_clock):
    other = add_job(job_clock, output_path=SAMPLE)
    url_a = _link(client, headers, RESTORE_JOB)
    url_b = _link(client, headers, other)
    assert url_a != url_b
    client.post(f"/jobs/{other}/reject", headers=headers)
    assert client.get(url_a).status_code == 200
    assert_error(client.get(url_b), 409, "preview_unavailable")


def test_token_bound_to_session_logout_revokes_only_that_session(client, accounts):
    h1 = session_headers(client, accounts, EDITOR)
    accounts.next_step()
    h2 = session_headers(client, accounts, AUTHORIZED)
    url1, url2 = _link(client, h1), _link(client, h2)
    assert client.get(url1).status_code == 200
    assert client.post("/auth/logout", headers=h1).status_code == 200
    assert_error(client.get(url1), 410, "preview_token_expired")
    assert client.get(url2).status_code == 200


def test_preview_link_requires_session_401(client):
    resp = client.post(f"/jobs/{RESTORE_JOB}/preview-link")
    assert_error(resp, 401, "unauthorized")
    resp = client.post(f"/jobs/{RESTORE_JOB}/preview-link", headers=auth_header("zly"))
    assert_error(resp, 401, "session_invalid")


def test_preview_link_unknown_job_404(client, headers):
    resp = client.post("/jobs/job_ffffffffffff/preview-link", headers=headers)
    assert_error(resp, 404)


def test_preview_token_masked_in_access_log():
    token = "abcDEF123.deadbeef"
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:1", "GET", f"/preview/{token}", "1.1", 200),
        None,
    )
    assert PreviewPathMaskFilter().filter(record)
    text = record.getMessage()
    assert token not in text
    assert "/preview/***" in text


# --- render -----------------------------------------------------------------------------
def test_approve_blocks_stale_preview_and_active_render(client, headers, worker, data_dir):
    url = f"/jobs/{RESTORE_JOB}"
    _manual(client, headers)
    blocked = client.post(f"{url}/approve", headers=headers)
    assert assert_error(blocked, 409, "preview_stale")["message_pl"] == (
        "Zmiany nie są jeszcze zastosowane w podglądzie. Najpierw wybierz „Zastosuj zmiany”."
    )
    worker.mode = "hold"
    assert client.post(f"{url}/render", headers=headers).status_code == 202
    assert_error(client.post(f"{url}/approve", headers=headers), 409, "render_in_progress")
    assert not (data_dir / "published" / RESTORE_JOB).exists()
    worker.release()
    wait_for_status(client, headers, RESTORE_JOB, "review")
    assert client.post(f"{url}/approve", headers=headers).status_code == 200


def test_render_cycle_review_running_review(client, headers, worker):
    worker.mode = "hold"
    resp = client.post(f"/jobs/{RESTORE_JOB}/render", headers=headers)
    assert resp.status_code == 202
    first = client.get(f"/jobs/{RESTORE_JOB}", headers=headers).json()
    assert first["status"] == "running" and first["progress"] == 0
    worker.mode = "done"
    worker.release()
    done = wait_for_status(client, headers, RESTORE_JOB, "review")
    assert done["progress"] == 100 and done["preview_stale"] is False
    assert "render_stub" not in done["warnings"]


def test_render_202_body_and_no_stub_warning(client, headers, worker):
    worker.mode = "done"
    before = client.get(f"/jobs/{RESTORE_JOB}", headers=headers).json()
    assert "render_stub" not in before["warnings"]
    resp = client.post(f"/jobs/{RESTORE_JOB}/render", headers=headers)
    assert resp.status_code == 202
    assert set(resp.json()) == {"job_id", "status", "message_pl"}
    assert resp.json()["status"] == "running"
    done = wait_for_status(client, headers, RESTORE_JOB, "review")
    assert done["preview_stale"] is False
    assert "render_stub" not in done["warnings"]
    client.post(f"/jobs/{RESTORE_JOB}/approve", headers=headers)
    assert (
        "render_stub" not in client.get(f"/jobs/{RESTORE_JOB}", headers=headers).json()["warnings"]
    )


def test_render_409_when_not_in_review(client, headers, job_clock, worker):
    queued = add_job(job_clock, status="queued")
    assert_error(client.post(f"/jobs/{queued}/render", headers=headers), 409, "job_not_in_review")
    worker.mode = "hold"
    client.post(f"/jobs/{RESTORE_JOB}/render", headers=headers)  # już running
    resp = client.post(f"/jobs/{RESTORE_JOB}/render", headers=headers)
    assert_error(resp, 409, "job_not_in_review")
    worker.release()


def test_render_requires_session_401(client):
    assert_error(client.post(f"/jobs/{RESTORE_JOB}/render"), 401, "unauthorized")


def test_get_job_has_preview_stale_and_is_pure(client, headers, worker):
    url = f"/jobs/{RESTORE_JOB}"
    assert client.get(url, headers=headers).json()["preview_stale"] is False
    det = _manual(client, headers)
    assert client.get(url, headers=headers).json()["preview_stale"] is True
    assert client.get(url, headers=headers).json()["preview_stale"] is True  # GET bez efektów
    worker.mode = "hold"
    client.post(f"/jobs/{RESTORE_JOB}/render", headers=headers)
    assert client.get(url, headers=headers).json()["preview_stale"] is True  # w trakcie
    worker.mode = "done"
    worker.release()
    wait_for_status(client, headers, RESTORE_JOB, "review")
    assert client.get(url, headers=headers).json()["preview_stale"] is False
    patched = client.patch(
        f"{url}/detections/{det['id']}", json={"status": "rejected"}, headers=headers
    )
    assert patched.status_code == 200
    assert client.get(url, headers=headers).json()["preview_stale"] is True


def test_patch_and_post_do_not_change_preview_before_render(client, headers):
    url = _link(client, headers)
    before = client.get(url).content
    _manual(client, headers)
    assert client.get(url).content == before


def test_change_during_render_keeps_preview_stale(client, headers, worker):
    worker.mode = "hold"
    client.post(f"/jobs/{RESTORE_JOB}/render", headers=headers)
    _manual(client, headers)  # zmiana w trakcie renderu
    worker.mode = "done"
    worker.release()
    body = wait_for_status(client, headers, RESTORE_JOB, "review")
    assert body["preview_stale"] is True
