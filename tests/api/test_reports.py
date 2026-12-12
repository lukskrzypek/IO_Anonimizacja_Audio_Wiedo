"""Raporty: właściwe zadanie, format json/csv, zabezpieczenie CSV przed formułami."""

from __future__ import annotations

import csv
import io

import pytest

from api import store
from api.main import csv_safe
from api.schemas import Detection
from tests.api.conftest import EDITOR, RESTORE_JOB, add_job, assert_error, session_headers


@pytest.fixture
def headers(client, accounts):
    return session_headers(client, accounts, EDITOR)


def _det(det_id: str, kind: str, status: str = "auto") -> Detection:
    return Detection(id=det_id, type=kind, start_ms=0, end_ms=10, status=status)  # type: ignore[arg-type]


def test_job_report_is_for_the_requested_job(client, headers, job_clock):
    a = add_job(job_clock, name="pierwszy.mp4")
    b = add_job(job_clock, name="drugi.mp4")
    store.JOBS.add_detections(a, [_det("det_v0001", "face"), _det("det_v0002", "plate")])
    store.JOBS.add_detections(
        b,
        [
            _det("det_v0001", "face"),
            _det("det_v0002", "face", "rejected"),
            _det("det_a0001", "speech_pii"),
            _det("det_a0002", "voice"),
            _det("det_v0003", "text"),
        ],
    )
    ra = client.get(f"/jobs/{a}/report", headers=headers).json()
    rb = client.get(f"/jobs/{b}/report", headers=headers).json()
    assert ra == {"file": "pierwszy.mp4", "faces": 1, "plates": 1, "text": 0, "speech": 0,
                  "anonymized_total": 2}  # fmt: skip
    assert rb == {"file": "drugi.mp4", "faces": 2, "plates": 0, "text": 1, "speech": 2,
                  "anonymized_total": 4}  # fmt: skip


def test_job_report_unknown_job_is_404(client, headers):
    assert_error(client.get("/jobs/job_ffffffffffff/report", headers=headers), 404)


def test_report_does_not_change_state(client, headers):
    before = store.JOBS.snapshot(RESTORE_JOB)
    for _ in range(3):
        client.get(f"/jobs/{RESTORE_JOB}/report", headers=headers)
        client.get("/reports/global", headers=headers)
    assert store.JOBS.snapshot(RESTORE_JOB) == before


def test_global_json(client, headers, job_clock):
    add_job(job_clock, name="x.mp4")
    body = client.get("/reports/global", headers=headers).json()
    assert body["jobs_total"] == 2 and len(body["items"]) == 2
    assert client.get("/reports/global?format=json", headers=headers).json() == body


@pytest.mark.parametrize("value", ["xml", "CSV", "", "csv;x", "pdf"])
def test_other_formats_are_422(client, headers, value):
    resp = client.get("/reports/global", params={"format": value}, headers=headers)
    body = assert_error(resp, 422, "validation_error")
    assert "json albo csv" in body["message_pl"]


def test_csv_neutralizes_formulas(client, headers, job_clock):
    evil = [
        "=cmd|' /C calc'!A0",
        "+1+1",
        "-2+3",
        "@SUM(A1)",
        "zwykly.mp4",
        'z "cudzyslowem", i przecinkiem.mp4',
    ]
    for name in evil:
        add_job(job_clock, name=name)
    resp = client.get("/reports/global?format=csv", headers=headers)
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(resp.text)))
    assert rows[0] == ["file", "faces", "plates", "text", "speech", "anonymized_total"]
    files = {r[0] for r in rows[1:]}
    assert {"'=cmd|' /C calc'!A0", "'+1+1", "'-2+3", "'@SUM(A1)"} <= files
    assert "zwykly.mp4" in files and 'z "cudzyslowem", i przecinkiem.mp4' in files
    assert not [f for f in files if f[:1] in "=+-@"]
    assert all(len(r) == 6 for r in rows)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("=1", "'=1"),
        ("+1", "'+1"),
        ("-1", "'-1"),
        ("@a", "'@a"),
        ("\tx", "'\tx"),
        ("ok", "ok"),
        (5, "5"),
    ],
)
def test_csv_safe(raw, expected):
    assert csv_safe(raw) == expected
