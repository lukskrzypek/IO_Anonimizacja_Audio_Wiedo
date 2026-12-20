"""Wspólne fixtures testów API: prawdziwy moduł security w katalogu tymczasowym, sterowany zegar."""

from __future__ import annotations

import shutil
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

import pyotp
import pytest
from fastapi.testclient import TestClient

import api.main as api_main
import api.queue as api_queue
import core.bootstrap as bootstrap
import security
from api import previews, store
from core import jobstate
from core.config import JobConfig
from security import config as sec_config

EDITOR = ("edytor_test", "haslo-edytora-1")
AUTHORIZED = ("uprawniony_test", "haslo-uprawnionego-1")
RESTORE_JOB = "job_0123456789ab"  # format v0.3: job_ + 12 znaków hex
SAMPLE_PREVIEW = Path(__file__).resolve().parents[2] / "data" / "samples" / "sample_720p.mp4"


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
def data_dir(tmp_path, monkeypatch) -> Path:
    """ANON_DATA_DIR testu: jedyny katalog danych zadań (osobny od katalogu security)."""
    path = tmp_path / "apidata"
    monkeypatch.setenv("ANON_DATA_DIR", str(path))
    return path


class FakeWorker:
    """ATRAPA procesu roboczego: żadnego podprocesu ani modeli. Tryb ustawia test.

    ``hold`` (domyślny): czeka, aż test zwolni albo kolejka się zatrzyma, zadanie zostaje
    ``running``. ``done``: zapisuje detekcje i stan ``review``. ``error``: zapisuje błąd
    po polsku. ``crash``: kończy się kodem 1 bez raportu. ``block_after_done`` to jedno zwolnienie.
    """

    def __init__(self) -> None:
        self.mode = "hold"
        self.calls: list[str] = []
        self.release_event = threading.Event()
        self.on_call: Callable[[Path], None] | None = None
        self.gate: threading.Event | None = None  # gdy ustawiony, tryby done/error/crash czekają

    def release(self) -> None:
        self.release_event.set()

    def __call__(
        self,
        job_dir: Path,
        env: dict[str, str],
        should_stop: Callable[[], bool],
        extra_args: list[str] | None = None,
    ) -> int:
        self.calls.append(job_dir.name)
        if self.on_call is not None:
            self.on_call(job_dir)
        if self.gate is not None and self.mode != "hold":
            self.gate.wait(timeout=10)
        if self.mode == "hold":
            while not self.release_event.is_set() and not should_stop():
                time.sleep(0.01)
            if should_stop() and not self.release_event.is_set():
                return 0
            self.mode = "done"
        render = bool(extra_args and "--render" in extra_args)
        if self.mode == "done":
            if not render:
                jobstate.atomic_write_json(
                    job_dir / jobstate.DETECTIONS_FILE,
                    [
                        {
                            "id": "det_v0001",
                            "type": "face",
                            "start_ms": 0,
                            "end_ms": 500,
                            "bbox": [0.1, 0.1, 0.2, 0.2],
                            "track_id": 1,
                            "confidence": 0.9,
                            "label": None,
                            "status": "auto",
                        }
                    ],
                )
            target = 0
            try:
                meta = jobstate.read_json(job_dir / jobstate.JOB_FILE)
                target = int(meta.get("render_target_version", meta.get("version", 0)))
            except (OSError, ValueError, TypeError):
                target = 0
            output_name = None
            for candidate in sorted(job_dir.glob("output.*")):
                if candidate.is_file():
                    output_name = candidate.name
                    break
            if output_name is None:
                source = next((p for p in sorted(job_dir.glob("input.*")) if p.is_file()), None)
                if source is not None:
                    dest = job_dir / f"output{source.suffix.lower()}"
                    dest.write_bytes(source.read_bytes())
                    output_name = dest.name
            jobstate.update_state(
                job_dir,
                status="review",
                progress=100,
                warnings=["video_stub"],
                output=output_name,
                rendered_version=target if render else 0,
            )
            return 0
        if self.mode == "error":
            jobstate.update_state(
                job_dir, status="error", error_pl="Nie udało się przetworzyć obrazu."
            )
            return 1
        return 1  # crash


@pytest.fixture(autouse=True)
def worker(monkeypatch) -> Iterator[FakeWorker]:
    fake = FakeWorker()
    monkeypatch.setattr(api_queue, "launch_worker", fake)
    yield fake
    fake.release()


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
def job_clock(monkeypatch) -> dict[str, float]:
    """Sterowany zegar magazynu zadań (postęp atrapy zależy od czasu, nie od odczytów)."""
    state = {"t": 1000.0}
    monkeypatch.setattr(store.JOBS, "clock", lambda: state["t"])
    return state


@pytest.fixture(autouse=True)
def _fresh_stores(job_clock, data_dir) -> Iterator[None]:
    store.JOBS.clear()
    store.STREAMS.clear()
    previews.PREVIEWS.clear()
    sample = SAMPLE_PREVIEW if SAMPLE_PREVIEW.is_file() else None
    add_job(job_clock, RESTORE_JOB, age=100.0, output_path=sample)  # stan `review`
    yield
    store.JOBS.clear()
    store.STREAMS.clear()
    previews.PREVIEWS.clear()


def add_job(
    job_clock: dict[str, float],
    job_id: str | None = None,
    *,
    age: float = 100.0,
    name: str = "reportaz.mp4",
    scope: tuple[str, ...] = ("face",),
    status: str = "review",
    progress: int | None = None,
    output_path: Path | None = None,
) -> str:
    """Dodaje zadanie bez uploadu (ATRAPA rekordu); ``age`` to sekundy od utworzenia."""
    job_id = job_id or store.JOBS.reserve_id()
    store.JOBS.add(
        store.JobRecord(
            job_id=job_id,
            created_at=job_clock["t"] - age,
            config=JobConfig(scope=scope),
            display_name=name,
            input_path=None,
            warnings=["video_stub"],
            status=status,
            progress=progress if progress is not None else (100 if status == "review" else 0),
            output_path=output_path,
        )
    )
    if output_path is not None and Path(output_path).is_file():
        dest = store.JOBS.job_dir(job_id) / f"output{Path(output_path).suffix.lower() or '.mp4'}"
        src = Path(output_path)
        if src.resolve() != dest.resolve():
            dest.write_bytes(src.read_bytes())
        jobstate.update_state(store.JOBS.job_dir(job_id), output=dest.name)
    return job_id


@pytest.fixture
def client(tmp_path) -> Iterator[TestClient]:
    with TestClient(api_main.app, raise_server_exceptions=False) as c:
        profile = c.app.state.profile  # type: ignore[attr-defined]
        photos = tmp_path / "photos"
        photos.mkdir()
        c.app.state.profile = replace(  # type: ignore[attr-defined]
            profile,
            data_dir=tmp_path / "apidata",
            max_upload_bytes=256 * 1024,
            reporter_photos_dir=photos,
        )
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


# --- pomocnicy uploadu ---------------------------------------------------------------
FAKE_MP4 = b"\x00\x00\x00\x18ftypisom" + b"\x00" * 200  # sygnatura OK, ale nie prawdziwy film
FAKE_MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 200
HAS_FFPROBE = shutil.which("ffprobe") is not None and shutil.which("ffmpeg") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFPROBE, reason="brak ffmpeg/ffprobe w PATH")


@pytest.fixture(scope="session")
def sample_mp4(tmp_path_factory) -> bytes:
    """Prawdziwy krótki MP4 720p z ``scripts/make_samples.py``."""
    if not HAS_FFPROBE:
        pytest.skip("brak ffmpeg/ffprobe w PATH")
    import make_samples

    out = tmp_path_factory.mktemp("samples")
    written = make_samples.make_samples(out, duration_s=0.5, fps=10)
    return written[0].read_bytes()


def set_profile(client: TestClient, **changes) -> None:
    client.app.state.profile = replace(client.app.state.profile, **changes)  # type: ignore[attr-defined]


def post_job(
    client: TestClient,
    headers: dict[str, str],
    content: bytes | None,
    *,
    filename: str = "film.mp4",
    config: object = None,
    raw_config: str | None = None,
):
    """POST /jobs jako multipart; ``config=None`` oznacza poprawną konfigurację."""
    import json

    files = {} if content is None else {"file": (filename, content, "application/octet-stream")}
    if raw_config is None:
        raw_config = json.dumps({"scope": ["face"]} if config is None else config)
    return client.post("/jobs", files=files, data={"config": raw_config}, headers=headers)


def wait_for_status(
    client: TestClient, headers: dict[str, str], job_id: str, want: str, timeout: float = 10.0
) -> dict:
    """Odpytuje GET /jobs/{id} do chwili, gdy status = ``want`` (kolejka działa w tle)."""
    deadline = time.monotonic() + timeout
    body: dict = {}
    while time.monotonic() < deadline:
        body = client.get(f"/jobs/{job_id}", headers=headers).json()
        if body.get("status") == want:
            return body
        time.sleep(0.02)
    raise AssertionError(f"status {want!r} nie pojawił się, ostatnio: {body}")


def assert_error(resp, status: int, code: str | None = None) -> dict:
    assert resp.status_code == status, resp.text
    body = resp.json()
    assert set(body) == {"code", "message_pl"}
    assert body["message_pl"]
    assert "Traceback" not in resp.text
    if code is not None:
        assert body["code"] == code
    return body
