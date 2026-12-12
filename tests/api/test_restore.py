"""POST /jobs/{id}/restore: rola z sesji, ponowne 2FA, audyt, 501 bez core.restore_original."""

from __future__ import annotations

import pytest

import core
import security
from tests.api.conftest import AUTHORIZED, EDITOR, RESTORE_JOB, session_headers

URL = f"/jobs/{RESTORE_JOB}/restore"


def _events(job_id: str = RESTORE_JOB) -> list[str]:
    return [r["event"] for r in security.read_audit() if r["job_id"] == job_id]


@pytest.fixture
def no_core_restore(monkeypatch):
    monkeypatch.delattr(core, "restore_original", raising=False)


def test_editor_gets_403_and_audit(client, accounts, no_core_restore):
    headers = session_headers(client, accounts, EDITOR)
    accounts.next_step()
    resp = client.post(URL, json={"totp_code": accounts.code(EDITOR[0])}, headers=headers)
    assert resp.status_code == 403
    assert resp.json()["code"] == "role_denied"
    assert set(resp.json()) == {"code", "message_pl"}
    assert _events() == ["restore_denied"]


def test_role_header_is_ignored(client, accounts, no_core_restore):
    headers = session_headers(client, accounts, EDITOR) | {"X-User-Role": "authorized"}
    accounts.next_step()
    resp = client.post(URL, json={"totp_code": accounts.code(EDITOR[0])}, headers=headers)
    assert resp.status_code == 403
    assert resp.json()["code"] == "role_denied"


def test_authorized_with_wrong_code_gets_403_and_audit(client, accounts, no_core_restore):
    headers = session_headers(client, accounts, AUTHORIZED)
    accounts.next_step()
    resp = client.post(URL, json={"totp_code": "000000"}, headers=headers)
    assert resp.status_code == 403
    assert resp.json()["code"] == "totp_invalid"
    assert _events() == ["restore_denied"]


def test_same_totp_step_as_login_is_403(client, accounts, no_core_restore):
    headers = session_headers(client, accounts, AUTHORIZED)
    resp = client.post(URL, json={"totp_code": accounts.code(AUTHORIZED[0])}, headers=headers)
    assert resp.status_code == 403
    assert resp.json()["code"] == "totp_wait_next_code"
    assert _events() == ["restore_denied"]


def test_authorized_ok_without_core_restore_is_501_with_audit(client, accounts, no_core_restore):
    headers = session_headers(client, accounts, AUTHORIZED)
    accounts.next_step()
    resp = client.post(URL, json={"totp_code": accounts.code(AUTHORIZED[0])}, headers=headers)
    assert resp.status_code == 501
    body = resp.json()
    assert body["code"] == "restore_unavailable"
    assert set(body) == {"code", "message_pl"}
    assert "restored" not in body
    assert _events() == ["restore", "restore_unavailable"]
    assert security.verify_audit_chain()


def test_authorized_ok_calls_core_restore_when_it_exists(client, accounts, monkeypatch):
    called: list[str] = []
    monkeypatch.setattr(core, "restore_original", called.append, raising=False)
    headers = session_headers(client, accounts, AUTHORIZED)
    accounts.next_step()
    resp = client.post(URL, json={"totp_code": accounts.code(AUTHORIZED[0])}, headers=headers)
    assert resp.status_code == 200
    assert resp.json()["restored"] is True
    assert called == [RESTORE_JOB]
    assert _events() == ["restore"]


def test_core_restore_failure_is_not_reported_as_success(client, accounts, monkeypatch):
    def boom(job_id: str) -> None:
        raise RuntimeError("C:\\tajna\\sciezka")

    monkeypatch.setattr(core, "restore_original", boom, raising=False)
    headers = session_headers(client, accounts, AUTHORIZED)
    accounts.next_step()
    resp = client.post(URL, json={"totp_code": accounts.code(AUTHORIZED[0])}, headers=headers)
    assert resp.status_code == 500
    assert "restored" not in resp.json()
    assert "tajna" not in resp.text


@pytest.mark.parametrize("job_id", ["job_ffffffffffff", "no-such", "job_001", "job_ZZZZ"])
def test_unknown_job_is_404_not_restored(client, accounts, no_core_restore, job_id):
    headers = session_headers(client, accounts, AUTHORIZED)
    accounts.next_step()
    resp = client.post(
        f"/jobs/{job_id}/restore", json={"totp_code": accounts.code(AUTHORIZED[0])}, headers=headers
    )
    assert resp.status_code == 404
    assert set(resp.json()) == {"code", "message_pl"}
    assert "restored" not in resp.json()


def test_restore_requires_token(client, no_core_restore):
    resp = client.post(URL, json={"totp_code": "123456"}, headers={"X-User-Role": "authorized"})
    assert resp.status_code == 401
