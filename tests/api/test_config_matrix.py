"""Macierz walidacji konfiguracji na POST /jobs i POST /streams (CONTRACTS v0.3 pkt e, i)."""

from __future__ import annotations

import pytest

from tests.api.conftest import (
    EDITOR,
    FAKE_MP4,
    assert_error,
    post_job,
    session_headers,
)

BAD_CONFIGS = [
    ("{nie json", None, "config_invalid"),
    ("[]", None, "config_invalid"),
    ('"tekst"', None, "config_invalid"),
    (None, {}, "scope_empty"),
    (None, {"scope": []}, "scope_empty"),
    (None, {"scope": ["video"]}, "scope_invalid"),
    (None, {"scope": ["face", "face"]}, "scope_invalid"),
    (None, {"scope": [[1]]}, "config_invalid"),
    (None, {"scope": "face"}, "scope_invalid"),
    (None, {"scope": ["face"], "retention_days": 4}, "retention_out_of_range"),
    (None, {"scope": ["face"], "retention_days": 31}, "retention_out_of_range"),
    (None, {"scope": ["face"], "retention_days": "14"}, "retention_out_of_range"),
    (None, {"scope": ["face"], "language": "de"}, "language_invalid"),
    (None, {"scope": ["face"], "voice_mode": "pitch"}, "voice_mode_invalid"),
    (None, {"scope": ["face"], "voice_mode": ["mute"]}, "config_invalid"),
    (None, {"scope": ["face"], "voice_mode": "modify"}, "voice_mode_unavailable"),
    (None, {"scope": ["face"], "reporter_photos": ["..\\x.jpg"]}, "reporter_photos_invalid"),
    (None, {"scope": ["face"], "reporter_photos": ["../x.jpg"]}, "reporter_photos_invalid"),
    (None, {"scope": ["face"], "reporter_photos": ["/abs/x.jpg"]}, "reporter_photos_invalid"),
    (None, {"scope": ["face"], "reporter_photos": ["C:\\x.jpg"]}, "reporter_photos_invalid"),
    (None, {"scope": ["face"], "reporter_photos": ["a/b.jpg"]}, "reporter_photos_invalid"),
    (None, {"scope": ["face"], "reporter_photos": [".."]}, "reporter_photos_invalid"),
    (None, {"scope": ["face"], "reporter_photos": ["nie_ma.jpg"]}, "reporter_photos_invalid"),
]


@pytest.mark.parametrize(("raw", "config", "code"), BAD_CONFIGS)
def test_bad_job_config_is_422_with_core_message(client, accounts, raw, config, code):
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(client, headers, FAKE_MP4, config=config, raw_config=raw)
    body = assert_error(resp, 422, code)
    assert "detail" not in body
    assert "x.jpg" not in resp.text  # nazwy z wejścia nie wracają w odpowiedzi


def test_missing_config_field_is_scope_empty(client, accounts):
    headers = session_headers(client, accounts, EDITOR)
    files = {"file": ("film.mp4", FAKE_MP4, "application/octet-stream")}
    resp = client.post("/jobs", files=files, headers=headers)
    assert_error(resp, 422, "scope_empty")


@pytest.mark.parametrize(("raw", "config", "code"), BAD_CONFIGS[3:])
def test_bad_stream_config_matches_job_config(client, accounts, raw, config, code):
    headers = session_headers(client, accounts, EDITOR)
    body = {"rtsp_in": "rtsp://kamera/in", "rtsp_out": "rtsp://serwer/out", "config": config}
    resp = client.post("/streams", json=body, headers=headers)
    assert_error(resp, 422, code)


def test_config_errors_do_not_leave_files(client, accounts, tmp_path):
    headers = session_headers(client, accounts, EDITOR)
    post_job(client, headers, FAKE_MP4, config={"scope": []})
    leftovers = [
        p
        for p in (tmp_path / "apidata").rglob("*")
        if p.is_file() and "job_0123456789ab" not in p.parts
    ]
    assert leftovers == []


def test_valid_photo_name_is_accepted_by_config_stage(client, accounts, tmp_path):
    (tmp_path / "photos" / "reporter.jpg").write_bytes(b"x")
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(
        client, headers, FAKE_MP4, config={"scope": ["face"], "reporter_photos": ["reporter.jpg"]}
    )
    # konfiguracja przeszła; dopiero film nie jest prawdziwy (validate_media)
    assert resp.status_code == 422
    assert resp.json()["code"] not in {"reporter_photos_invalid", "config_invalid"}


def test_unknown_error_shape_has_no_detail(client, accounts):
    headers = session_headers(client, accounts, EDITOR)
    resp = client.post(
        "/jobs", content=b"{}", headers=headers | {"Content-Type": "application/json"}
    )
    assert_error(resp, 422, "upload_invalid")
