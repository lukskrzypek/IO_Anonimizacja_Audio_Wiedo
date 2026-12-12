"""Detekcje: walidacja bbox/czasu/label, id det_m, PATCH tylko status i bbox, izolacja zadań."""

from __future__ import annotations

import pytest

from tests.api.conftest import EDITOR, add_job, assert_error, session_headers

GOOD = {"type": "face", "start_ms": 100, "end_ms": 900, "bbox": [0.1, 0.2, 0.3, 0.4]}


@pytest.fixture
def headers(client, accounts):
    return session_headers(client, accounts, EDITOR)


@pytest.fixture
def job(job_clock):
    return add_job(job_clock)


def _add(client, headers, job, **changes):
    return client.post(f"/jobs/{job}/detections", json=GOOD | changes, headers=headers)


def test_manual_detection_gets_det_m_ids_in_sequence(client, headers, job):
    first = _add(client, headers, job)
    second = _add(client, headers, job)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["id"] == "det_m0001" and second.json()["id"] == "det_m0002"
    assert first.json()["status"] == "manual"


def test_ids_are_per_job_and_jobs_are_isolated(client, headers, job, job_clock):
    other = add_job(job_clock)
    _add(client, headers, job)
    _add(client, headers, job)
    assert _add(client, headers, other).json()["id"] == "det_m0001"
    assert len(client.get(f"/jobs/{job}/detections", headers=headers).json()) == 2
    assert len(client.get(f"/jobs/{other}/detections", headers=headers).json()) == 1


@pytest.mark.parametrize(
    "bbox",
    [
        [0.1, 0.1, 0.0, 0.2],  # w = 0
        [0.1, 0.1, 0.2, 0.0],  # h = 0
        [0.1, 0.1, -0.2, 0.2],
        [0.1, 0.1, 0.2],
        [0.1, 0.1, 0.2, 0.2, 0.5],
        [-0.1, 0.1, 0.2, 0.2],
        [0.1, 0.1, 1.5, 0.2],
        [0.1, "a", 0.2, 0.2],
        [],
    ],
)
def test_bad_bbox_is_422(client, headers, job, bbox):
    resp = _add(client, headers, job, bbox=bbox)
    body = assert_error(resp, 422, "validation_error")
    assert "Ramka" in body["message_pl"]


def test_bbox_edges_are_allowed(client, headers, job):
    assert _add(client, headers, job, bbox=[0.0, 0.0, 1.0, 1.0]).status_code == 200
    assert _add(client, headers, job, type="speech_pii", bbox=None).status_code == 200


def test_time_order_is_checked(client, headers, job):
    assert _add(client, headers, job, start_ms=500, end_ms=500).status_code == 200
    body = assert_error(_add(client, headers, job, start_ms=901, end_ms=900), 422)
    assert "Czas" in body["message_pl"]
    assert_error(_add(client, headers, job, start_ms=-1), 422)


@pytest.mark.parametrize("label", ["name", "phone", "email", "pesel", "address", "plate", None])
def test_whitelisted_labels(client, headers, job, label):
    assert _add(client, headers, job, label=label).json()["label"] == label


@pytest.mark.parametrize("label", ["iban", "NAME", "", "name "])
def test_other_labels_are_422(client, headers, job, label):
    body = assert_error(_add(client, headers, job, label=label), 422)
    assert "Etykieta" in body["message_pl"]


def test_unknown_type_is_422(client, headers, job):
    assert_error(_add(client, headers, job, type="ear"), 422)


def test_patch_changes_only_status_and_bbox(client, headers, job):
    det = _add(client, headers, job).json()["id"]
    url = f"/jobs/{job}/detections/{det}"
    resp = client.patch(
        url, json={"status": "approved", "bbox": [0.5, 0.5, 0.2, 0.2]}, headers=headers
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "approved" and resp.json()["bbox"] == [0.5, 0.5, 0.2, 0.2]
    stored = client.get(f"/jobs/{job}/detections", headers=headers).json()[0]
    assert stored["type"] == "face" and stored["start_ms"] == 100 and stored["id"] == det


@pytest.mark.parametrize(
    "patch",
    [{"label": "name"}, {"id": "det_x"}, {"type": "plate"}, {"start_ms": 5}, {"confidence": 0.1}],
)
def test_patch_rejects_other_fields(client, headers, job, patch):
    det = _add(client, headers, job).json()["id"]
    assert_error(client.patch(f"/jobs/{job}/detections/{det}", json=patch, headers=headers), 422)
    stored = client.get(f"/jobs/{job}/detections", headers=headers).json()[0]
    assert stored["label"] is None and stored["type"] == "face" and stored["confidence"] == 1.0


def test_patch_validates_bbox_and_status(client, headers, job):
    det = _add(client, headers, job).json()["id"]
    url = f"/jobs/{job}/detections/{det}"
    assert_error(client.patch(url, json={"bbox": [0.1, 0.1, 0, 0.1]}, headers=headers), 422)
    assert_error(client.patch(url, json={"status": "hacked"}, headers=headers), 422)


def test_foreign_ids_are_404(client, headers, job, job_clock):
    other = add_job(job_clock)
    det = _add(client, headers, job).json()["id"]
    resp = client.patch(
        f"/jobs/{other}/detections/{det}", json={"status": "approved"}, headers=headers
    )
    assert_error(resp, 404)
    assert_error(client.patch(f"/jobs/{job}/detections/det_nie_ma", json={}, headers=headers), 404)
    for method, path in [("GET", "detections"), ("POST", "detections")]:
        resp = client.request(method, f"/jobs/job_ffffffffffff/{path}", json=GOOD, headers=headers)
        assert_error(resp, 404)


def test_responses_are_copies(client, headers, job):
    from api import store

    _add(client, headers, job)
    mutated = store.JOBS.detections(job)
    mutated[0].status = "rejected"
    assert store.JOBS.detections(job)[0].status == "manual"
