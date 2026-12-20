"""Kształt błędów, biała lista plików GUI, nagłówki bezpieczeństwa, lifespan."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import api.main as api_main
from tests.api.conftest import EDITOR, RESTORE_JOB, session_headers


def _assert_shape(body: dict) -> None:
    assert set(body) == {"code", "message_pl"}
    assert all(isinstance(v, str) and v for v in body.values())


# --- kształt błędów ----------------------------------------------------------------------------
def test_unknown_path_has_error_shape(client):
    resp = client.get("/nie-ma-takiej-sciezki")
    assert resp.status_code == 404
    _assert_shape(resp.json())


def test_wrong_method_has_error_shape(client):
    resp = client.get("/auth/login")
    assert resp.status_code == 405
    _assert_shape(resp.json())
    assert "Method" not in resp.text


def test_validation_error_has_error_shape_without_paths(client):
    resp = client.post("/auth/login", json={"login": 1})
    assert resp.status_code == 422
    body = resp.json()
    _assert_shape(body)
    assert body["code"] == "validation_error"
    assert "loc" not in resp.text and "body" not in body and "password" not in resp.text


def test_http_exception_from_endpoint_has_error_shape(client, accounts):
    headers = session_headers(client, accounts, EDITOR)
    resp = client.get("/jobs/job_nie_ma", headers=headers)
    assert resp.status_code == 404
    _assert_shape(resp.json())


def test_validation_error_with_session_has_error_shape(client, accounts):
    headers = session_headers(client, accounts, EDITOR)
    resp = client.post("/streams", json={"rtsp_in": "rtsp://a"}, headers=headers)
    assert resp.status_code == 422
    _assert_shape(resp.json())


def test_unhandled_error_is_polish_without_details(client, accounts, monkeypatch):
    def boom(job_id: str):
        raise RuntimeError("C:\\tajna\\sciezka.py")

    monkeypatch.setattr(api_main.JOBS, "status_full", boom)
    headers = session_headers(client, accounts, EDITOR)
    resp = client.get(f"/jobs/{RESTORE_JOB}", headers=headers)
    assert resp.status_code == 500
    _assert_shape(resp.json())
    assert resp.json()["code"] == "internal_error"
    assert "Traceback" not in resp.text and ".py" not in resp.text and "tajna" not in resp.text


# --- pliki GUI ---------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["index.html", "app.js", "logic.js", "styles.css", "i18n_pl.json"])
def test_whitelisted_assets_are_served_without_session(client, name):
    assert client.get(f"/static/{name}").status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/static/__init__.py",
        "/static/__pycache__",
        "/static/nie_ma.js",
        "/static/",
        "/static",
        "/static/..%2fapi%2fmain.py",
        "/static/%2e%2e/api/main.py",
        "/static/sub/app.js",
    ],
)
def test_files_outside_whitelist_are_404(client, path):
    resp = client.get(path)
    assert resp.status_code == 404
    assert "import" not in resp.text


def test_static_404_has_error_shape(client):
    _assert_shape(client.get("/static/__init__.py").json())


def test_index_is_public(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]


# --- nagłówki ----------------------------------------------------------------------------------
@pytest.mark.parametrize("path", ["/", "/static/app.js", "/auth/login", "/jobs/x", "/nic"])
def test_security_headers_everywhere(client, path):
    resp = client.get(path)
    csp = resp.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "unsafe-inline" not in csp and "unsafe-eval" not in csp
    assert resp.headers["x-frame-options"] == "DENY"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["referrer-policy"] == "no-referrer"


@pytest.mark.parametrize(
    "path", ["/auth/login", "/auth/logout", f"/jobs/{RESTORE_JOB}", "/reports/global"]
)
def test_api_responses_are_no_store(client, path):
    assert client.get(path).headers["cache-control"] == "no-store"


def test_authenticated_api_response_is_no_store(client, accounts):
    headers = session_headers(client, accounts, EDITOR)
    resp = client.get(f"/jobs/{RESTORE_JOB}", headers=headers)
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == "no-store"


def test_login_response_is_no_store(client, accounts):
    resp = client.post("/auth/login", json={"login": "a", "password": "b", "totp_code": "c"})
    assert resp.headers["cache-control"] == "no-store"


def test_gui_has_no_inline_script():
    html = (api_main.GUI_DIR / "index.html").read_text(encoding="utf-8")
    import re

    assert not re.search(r"<script(?![^>]*\bsrc=)", html)
    assert not re.search(r"\son\w+\s*=", html)


# --- lifespan ----------------------------------------------------------------------------------
def test_lifespan_registers_modules_and_loads_profile(_no_real_modules, monkeypatch):
    """API tylko rejestruje moduły (restore); modele ładuje worker przy przetwarzaniu."""
    monkeypatch.setenv("APP_PROFILE", "dev")
    with TestClient(api_main.app) as c:
        assert len(_no_real_modules) == 1
        assert c.app.state.profile.device == "cpu"  # type: ignore[attr-defined]


def test_lifespan_honours_app_profile(monkeypatch):
    monkeypatch.setenv("APP_PROFILE", "gpu")
    with TestClient(api_main.app) as c:
        assert c.app.state.profile.device == "cuda"  # type: ignore[attr-defined]


def test_unknown_profile_stops_startup(monkeypatch):
    monkeypatch.setenv("APP_PROFILE", "nie_ma_takiego")
    with pytest.raises(Exception), TestClient(api_main.app):  # noqa: B017
        pass


def test_security_not_configured_gives_503(monkeypatch, client):
    import security

    security.reset()
    resp = client.post("/auth/login", json={"login": "abc", "password": "x", "totp_code": "123456"})
    assert resp.status_code == 503
    _assert_shape(resp.json())
    assert resp.json()["code"] == "security_unavailable"
    resp = client.get(f"/jobs/{RESTORE_JOB}", headers={"Authorization": "Bearer " + "0" * 64})
    assert resp.status_code == 503
