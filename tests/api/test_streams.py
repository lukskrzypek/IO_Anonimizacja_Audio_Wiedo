"""Transmisje: tylko rtsp://, config przez JobConfig, stan per transmisja, kopie."""

from __future__ import annotations

import re

import pytest

from api import store
from api.schemas import Detection
from tests.api.conftest import EDITOR, assert_error, session_headers

OK = {
    "rtsp_in": "rtsp://kamera:554/in",
    "rtsp_out": "rtsp://serwer/out",
    "config": {"scope": ["face"]},
}
ID_RE = re.compile(r"^stream_[0-9a-f]{16}$")


@pytest.fixture
def headers(client, accounts):
    return session_headers(client, accounts, EDITOR)


def _start(client, headers, **changes):
    return client.post("/streams", json=OK | changes, headers=headers)


def _det(det_id: str, start_ms: int) -> Detection:
    return Detection(id=det_id, type="face", start_ms=start_ms, end_ms=start_ms + 10)


def test_start_returns_unpredictable_id_and_running_status(client, headers):
    ids = {_start(client, headers).json()["stream_id"] for _ in range(5)}
    assert len(ids) == 5 and all(ID_RE.match(i) for i in ids)
    status = client.get(f"/streams/{next(iter(ids))}", headers=headers).json()
    assert status["status"] == "running" and status["detections_total"] == 0


@pytest.mark.parametrize(
    "field_name",
    ["rtsp_in", "rtsp_out"],
)
@pytest.mark.parametrize(
    "url",
    [
        "http://kamera/in",
        "https://kamera/in",
        "file:///etc/passwd",
        "rtsps://kamera/in",
        "rtsp:/kamera",
        "rtsp://",
        "rtsp:// kamera/in",
        "rtsp://kamera/in\r\nX: 1",
        "kamera/in",
        "",
        "rtsp://host:abc/x",
        "rtsp://" + "a" * 3000,
    ],
)
def test_only_rtsp_urls_are_accepted(client, headers, field_name, url):
    resp = _start(client, headers, **{field_name: url})
    assert_error(resp, 422, "rtsp_url_invalid")
    assert "kamera/in" not in resp.text and "passwd" not in resp.text


def test_stream_config_goes_through_core_job_config(client, headers):
    assert_error(_start(client, headers, config={"scope": []}), 422, "scope_empty")
    assert_error(
        _start(client, headers, config={"scope": ["face"], "language": "de"}),
        422,
        "language_invalid",
    )
    assert_error(
        _start(client, headers, config={"scope": ["face"], "voice_mode": "modify"}),
        422,
        "voice_mode_unavailable",
    )
    assert_error(
        _start(client, headers, config={"scope": ["face"], "voice_mode": "pitch"}),
        422,
        "voice_mode_invalid",
    )


def test_stop_affects_only_that_stream(client, headers):
    a = _start(client, headers).json()["stream_id"]
    b = _start(client, headers).json()["stream_id"]
    assert client.post(f"/streams/{a}/stop", headers=headers).json()["status"] == "stopped"
    assert client.get(f"/streams/{a}", headers=headers).json()["status"] == "stopped"
    assert client.get(f"/streams/{b}", headers=headers).json()["status"] == "running"


def test_detections_belong_to_their_stream_and_filter_by_since(client, headers):
    a = _start(client, headers).json()["stream_id"]
    b = _start(client, headers).json()["stream_id"]
    store.STREAMS.add_detections(a, [_det("det_v0001", 1000), _det("det_v0002", 5000)])
    got_a = client.get(f"/streams/{a}/detections", headers=headers).json()
    assert [d["id"] for d in got_a] == ["det_v0001", "det_v0002"]
    assert client.get(f"/streams/{b}/detections", headers=headers).json() == []
    since = client.get(f"/streams/{a}/detections?since_ms=2000", headers=headers).json()
    assert [d["id"] for d in since] == ["det_v0002"]
    assert client.get(f"/streams/{a}", headers=headers).json()["detections_total"] == 2
    assert client.get(f"/streams/{b}", headers=headers).json()["detections_total"] == 0
    assert_error(client.get(f"/streams/{a}/detections?since_ms=-1", headers=headers), 422)


@pytest.mark.parametrize("suffix", ["", "/detections", "/stop"])
def test_unknown_stream_is_404(client, headers, suffix):
    method = "POST" if suffix == "/stop" else "GET"
    resp = client.request(method, f"/streams/stream_nie_ma{suffix}", headers=headers)
    assert_error(resp, 404)


def test_store_returns_copies_not_shared_state(client, headers):
    a = _start(client, headers).json()["stream_id"]
    copy = store.STREAMS.status(a)
    copy.status = "error"
    copy.detections_total = 99
    again = store.STREAMS.status(a)
    assert again.status == "running" and again.detections_total == 0
    store.STREAMS.add_detections(a, [_det("det_v0001", 1)])
    leaked = store.STREAMS.detections(a, 0)
    leaked[0].status = "rejected"
    assert store.STREAMS.detections(a, 0)[0].status == "auto"
