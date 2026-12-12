"""Wspólne fixtures testów API: prawdziwy moduł security w katalogu tymczasowym, sterowany zegar."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import pyotp
import pytest
from fastapi.testclient import TestClient

import api.main as api_main
import core.bootstrap as bootstrap
import security
from security import config as sec_config

EDITOR = ("edytor_test", "haslo-edytora-1")
AUTHORIZED = ("uprawniony_test", "haslo-uprawnionego-1")
RESTORE_JOB = "job_0123456789ab"  # format v0.3: job_ + 12 znaków hex


@pytest.fixture(autouse=True)
def sec(tmp_path, monkeypatch) -> Iterator[None]:
    monkeypatch.delenv("ANON_SECURITY_DIR", raising=False)
    monkeypatch.delenv("ANON_MASTER_PASSPHRASE", raising=False)
    security.configure(tmp_path / "data", "haslo-glowne-testowe")
    yield
    security.reset()


@pytest.fixture
def clock(monkeypatch) -> dict[str, float]:
    state = {"t": 1_800_000_000.0}
    monkeypatch.setattr(sec_config, "now", lambda: state["t"])
    return state


@pytest.fixture(autouse=True)
def _no_real_modules(monkeypatch) -> list[int]:
    """Start API nie ładuje prawdziwych modułów ML; liczymy wywołania register_all."""
    calls: list[int] = []

    def fake() -> dict[str, bool]:
        calls.append(1)
        return {"video": False, "audio": False}

    monkeypatch.setattr(bootstrap, "register_all", fake)
    return calls


@pytest.fixture(autouse=True)
def _restore_job(monkeypatch) -> None:
    jobs = dict(api_main.STATE["jobs"])
    jobs[RESTORE_JOB] = {"status": "review", "progress": 100, "poll_step": 4, "detections": []}
    monkeypatch.setitem(api_main.STATE, "jobs", jobs)


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(api_main.app, raise_server_exceptions=False) as c:
        yield c


@dataclass
class Accounts:
    secrets: dict[str, str]
    clock: dict[str, float]

    def code(self, login: str) -> str:
        return pyotp.TOTP(self.secrets[login]).at(self.clock["t"])

    def next_step(self) -> None:
        self.clock["t"] += 31  # kolejny krok TOTP (30 s)


@pytest.fixture
def accounts(clock) -> Accounts:
    secrets = {
        EDITOR[0]: security.create_user(*EDITOR),
        AUTHORIZED[0]: security.create_user(*AUTHORIZED, role="authorized"),
    }
    return Accounts(secrets, clock)


def login(client: TestClient, acc: Accounts, who: tuple[str, str]):
    return client.post(
        "/auth/login",
        json={"login": who[0], "password": who[1], "totp_code": acc.code(who[0])},
    )


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def session_headers(client: TestClient, acc: Accounts, who: tuple[str, str]) -> dict[str, str]:
    resp = login(client, acc, who)
    assert resp.status_code == 200, resp.text
    return auth_header(resp.json()["token"])
