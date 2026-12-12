"""Logowanie, wylogowanie i wymóg sesji Bearer (CONTRACTS v0.3 pkt b, d)."""

from __future__ import annotations

import pytest

import security
from tests.api.conftest import (
    AUTHORIZED,
    EDITOR,
    RESTORE_JOB,
    Accounts,
    login,
    session_headers,
)

PROTECTED = [
    ("GET", "/jobs/job_001"),
    ("GET", "/jobs/job_001/detections"),
    ("POST", "/jobs/job_001/approve"),
    ("POST", "/jobs/job_0123456789ab/restore"),
    ("GET", "/jobs/job_001/report"),
    ("GET", "/reports/global"),
    ("GET", "/streams/stream_001"),
    ("POST", "/streams/stream_001/stop"),
    ("POST", "/auth/logout"),
]


def _assert_shape(body: dict) -> None:
    assert set(body) == {"code", "message_pl"}
    assert "detail" not in body


@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_missing_token_is_401(client, method, path):
    resp = client.request(method, path, json={"totp_code": "123456"})
    assert resp.status_code == 401
    _assert_shape(resp.json())
    assert resp.json()["code"] == "unauthorized"


@pytest.mark.parametrize("header", ["Basic abc", "Bearer", "Bearer ", "bearer"])
def test_malformed_authorization_header_is_401(client, header):
    resp = client.get(f"/jobs/{RESTORE_JOB}", headers={"Authorization": header})
    assert resp.status_code == 401
    _assert_shape(resp.json())


@pytest.mark.parametrize("token", ["garbage", "0" * 64, "zäöü", "a" * 5000])
def test_bad_token_is_401(client, accounts, token):
    headers = {"Authorization": b"Bearer " + token.encode("latin-1")}
    resp = client.get(f"/jobs/{RESTORE_JOB}", headers=headers)
    assert resp.status_code == 401
    _assert_shape(resp.json())
    assert resp.json()["code"] == "session_invalid"


def test_valid_token_gives_access(client, accounts):
    headers = session_headers(client, accounts, EDITOR)
    assert client.get(f"/jobs/{RESTORE_JOB}", headers=headers).status_code == 200


def test_expired_session_is_401(client, accounts, clock):
    headers = session_headers(client, accounts, EDITOR)
    clock["t"] += security.users.SESSION_TTL + 1
    resp = client.get(f"/jobs/{RESTORE_JOB}", headers=headers)
    assert resp.status_code == 401
    assert resp.json()["code"] == "session_invalid"


def test_logout_invalidates_token(client, accounts):
    headers = session_headers(client, accounts, EDITOR)
    assert client.post("/auth/logout", headers=headers).status_code == 200
    resp = client.get(f"/jobs/{RESTORE_JOB}", headers=headers)
    assert resp.status_code == 401
    assert resp.json()["code"] == "session_invalid"


def test_login_ok_returns_role_from_security_not_from_login_name(client, accounts):
    resp = login(client, accounts, EDITOR)
    assert resp.status_code == 200
    assert resp.json()["role"] == "editor"
    accounts.next_step()
    resp = login(client, accounts, AUTHORIZED)
    assert resp.json()["role"] == "authorized"


def test_login_name_admin_gets_no_special_role(client, clock):
    secret = security.create_user("admin", "haslo-admina-123")
    import pyotp

    resp = client.post(
        "/auth/login",
        json={"login": "admin", "password": "haslo-admina-123",
              "totp_code": pyotp.TOTP(secret).at(clock["t"])},
    )  # fmt: skip
    assert resp.status_code == 200
    assert resp.json()["role"] == "editor"


def test_login_failures_are_uniform(client, accounts):
    bad_password = client.post(
        "/auth/login",
        json={
            "login": EDITOR[0],
            "password": "zle-haslo-xxxx",
            "totp_code": accounts.code(EDITOR[0]),
        },
    )
    bad_code = client.post(
        "/auth/login",
        json={"login": EDITOR[0], "password": EDITOR[1], "totp_code": "000000"},
    )
    unknown_user = client.post(
        "/auth/login",
        json={"login": "nikt_taki", "password": "cokolwiek-123", "totp_code": "123456"},
    )
    any_password = client.post(
        "/auth/login",
        json={"login": "admin", "password": "haslo123", "totp_code": "abcdef"},
    )
    bodies = [r.json() for r in (bad_password, bad_code, unknown_user, any_password)]
    assert {r.status_code for r in (bad_password, bad_code, unknown_user, any_password)} == {401}
    assert all(b == bodies[0] for b in bodies)
    _assert_shape(bodies[0])
    assert bodies[0]["code"] == "invalid_credentials"


def test_login_lockout_is_done_by_security_and_looks_the_same(client, accounts):
    last = None
    for _ in range(security.users.MAX_FAILED + 1):
        last = client.post(
            "/auth/login",
            json={"login": EDITOR[0], "password": EDITOR[1], "totp_code": "000000"},
        )
    assert last is not None
    assert last.status_code == 401
    assert last.json() == {
        "code": "invalid_credentials",
        "message_pl": "Nieprawidłowe dane logowania.",
    }
    # konto zablokowane także dla poprawnych danych, z tym samym komunikatem
    resp = login(client, accounts, EDITOR)
    assert resp.status_code == 401
    assert resp.json()["code"] == "invalid_credentials"


def test_login_is_public_and_needs_no_token(client, accounts: Accounts):
    assert login(client, accounts, EDITOR).status_code == 200
