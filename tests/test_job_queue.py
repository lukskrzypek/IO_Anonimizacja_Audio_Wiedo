"""Szybkie testy kolejki, magazynu zadań, restartu i workera (bez modeli ML, bez podprocesów).

Launcher i pipeline to ATRAPY (oznaczone ``# ATRAPA``): sprawdzamy maszynę stanów, kolejność,
jedno zadanie naraz, odzyskiwanie po restarcie i obsługę błędów, nie jakość detekcji.
Prawdziwy pipeline testuje ``tests/api/test_e2e_job.py`` (slow).
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from api import queue as api_queue
from api.errors import api_error  # noqa: F401  (import sprawdza, że API ładuje się bez modeli)
from api.queue import JobQueue, worker_env
from api.store import JobRecord, JobStore
from core import datadir, jobstate, worker
from core.config import JobConfig
from core.errors import MediaError
from core.types import Detection

SECRET_NAME = "Jan_Kowalski_wywiad.mp4"
HAS_FFPROBE = shutil.which("ffprobe") is not None


@pytest.fixture
def data(tmp_path, monkeypatch) -> Path:
    path = tmp_path / "dane"
    monkeypatch.setenv("ANON_DATA_DIR", str(path))
    monkeypatch.delenv("ANON_SECURITY_DIR", raising=False)
    datadir.ensure_layout()
    return path


@pytest.fixture
def store(data) -> JobStore:
    return JobStore()


def make_job(
    store: JobStore,
    job_id: str,
    *,
    status: str = "queued",
    created_at: float = 1000.0,
    with_input: bool = True,
) -> Path:
    directory = store.job_dir(job_id)
    directory.mkdir(parents=True, exist_ok=True)
    if with_input:
        (directory / "input.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom")
    store.add(
        JobRecord(
            job_id=job_id,
            created_at=created_at,
            config=JobConfig(scope=("face",)),
            display_name=SECRET_NAME,
            input_path=None,
            warnings=[],
            status=status,
            progress=0 if status != "review" else 100,
        )
    )
    return directory


def wait_until(condition: Callable[[], bool], timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.01)
    raise AssertionError("warunek nie został spełniony w czasie")


class FakeLauncher:
    """ATRAPA workera: zapisuje stan review; liczy równoległość i kolejność uruchomień."""

    def __init__(self, gate: threading.Event | None = None, outcome: str = "done") -> None:
        self.gate = gate
        self.outcome = outcome
        self.order: list[str] = []
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def __call__(
        self,
        job_dir: Path,
        env: dict[str, str],
        should_stop: Callable[[], bool],
        extra_args: list[str] | None = None,
    ) -> int:
        del extra_args
        with self._lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            self.order.append(job_dir.name)
        try:
            if self.gate is not None:
                while not self.gate.is_set() and not should_stop():
                    time.sleep(0.005)
            if should_stop():
                return 1
            if self.outcome == "done":
                jobstate.update_state(job_dir, status="review", progress=100)
                return 0
            return 1  # crash bez raportu
        finally:
            with self._lock:
                self.active -= 1


def status_of(store: JobStore, job_id: str) -> str:
    return store.status(job_id)[0]


# --- maszyna stanów ---------------------------------------------------------------------
def test_new_job_is_queued_and_files_are_on_disk(store):
    directory = make_job(store, "job_000000000001")
    assert {p.name for p in directory.iterdir()} >= {"job.json", "state.json", "input.mp4"}
    assert store.status("job_000000000001") == ("queued", 0, [])
    assert not list(directory.glob("*.tmp"))  # zapis atomowy nie zostawia plików tymczasowych


def test_transitions_queued_running_review_published(store):
    job_id = "job_000000000002"
    directory = make_job(store, job_id)
    store.mark_running(job_id)
    assert status_of(store, job_id) == "running"
    with pytest.raises(Exception) as exc:  # approve przed review
        store.finish(job_id, "published")
    assert getattr(exc.value, "status_code", None) == 409
    jobstate.update_state(directory, status="review", progress=100)
    store.finish(job_id, "published")
    assert status_of(store, job_id) == "published"
    with pytest.raises(Exception) as again:
        store.finish(job_id, "rejected")
    assert getattr(again.value, "status_code", None) == 409


def test_state_survives_new_store_instance(store):
    make_job(store, "job_000000000003", status="review")
    store.finish("job_000000000003", "rejected")
    assert status_of(JobStore(), "job_000000000003") == "rejected"  # jak po restarcie serwera


@pytest.mark.parametrize("bad", ["job_../../x", "..", "job_ZZZZZZZZZZZZ", "job_0000000000011"])
def test_bad_job_id_is_404_not_path_access(store, bad):
    with pytest.raises(Exception) as exc:
        store.status(bad)
    assert getattr(exc.value, "status_code", None) == 404


def test_corrupt_job_json_gives_error_with_polish_message(store):
    directory = make_job(store, "job_000000000004")
    (directory / "job.json").write_text("{nie json", encoding="utf-8")
    status, _, _, _, message = store.status_full("job_000000000004")
    assert status == "error" and message == jobstate.MSG_RECORD_CORRUPT


def test_corrupt_state_json_gives_error(store):
    directory = make_job(store, "job_000000000005")
    (directory / "state.json").write_text("[]", encoding="utf-8")
    status, _, _, _, message = store.status_full("job_000000000005")
    assert status == "error" and message


# --- kolejka: jedno zadanie naraz, kolejność created_at ---------------------------------
def test_queue_runs_one_job_at_a_time_in_created_at_order(store):
    # dodane w odwrotnej kolejności niż created_at
    make_job(store, "job_00000000000c", created_at=3000.0)
    make_job(store, "job_00000000000a", created_at=1000.0)
    make_job(store, "job_00000000000b", created_at=2000.0)
    gate = threading.Event()
    launcher = FakeLauncher(gate)
    queue = JobQueue(store, launcher)
    queue.start()
    try:
        wait_until(lambda: launcher.order == ["job_00000000000a"])
        assert status_of(store, "job_00000000000a") == "running"
        assert status_of(store, "job_00000000000b") == "queued"  # kolejne czeka w queued
        assert status_of(store, "job_00000000000c") == "queued"
        gate.set()
        wait_until(
            lambda: (
                all(status_of(store, j) == "review" for j in launcher.order)
                and len(launcher.order) == 3
            )
        )
    finally:
        gate.set()
        queue.stop()
    assert launcher.order == ["job_00000000000a", "job_00000000000b", "job_00000000000c"]
    assert launcher.max_active == 1


def test_job_added_while_idle_is_picked_up_after_notify(store):
    launcher = FakeLauncher()
    queue = JobQueue(store, launcher)
    queue.start()
    try:
        time.sleep(0.05)
        make_job(store, "job_00000000000d")
        queue.notify()
        wait_until(lambda: status_of(store, "job_00000000000d") == "review")
    finally:
        queue.stop()


def test_settle_of_first_pass_does_not_drop_render_request(store):
    """Regresja: settle pipeline nie może zdjąć flagi renderu ustawionej tuż po review."""
    job_id = "job_0000000000aa"
    directory = make_job(store, job_id, status="review")
    store.start_render(job_id)
    store.settle_after_worker(job_id, render=False)
    assert store.is_render(job_id) is True
    assert jobstate.read_state(directory)["status"] == "running"


def test_worker_crash_without_report_gives_error_without_stack(store):
    make_job(store, "job_00000000000e")
    queue = JobQueue(store, FakeLauncher(outcome="crash"))
    queue.start()
    try:
        wait_until(lambda: status_of(store, "job_00000000000e") == "error")
    finally:
        queue.stop()
    status, _, _, _, message = store.status_full("job_00000000000e")
    assert message == jobstate.MSG_WORKER_DIED
    assert "Traceback" not in (store.job_dir("job_00000000000e") / "state.json").read_text("utf-8")


def test_launcher_exception_does_not_stop_the_queue(store):
    make_job(store, "job_000000000010", created_at=1.0)
    make_job(store, "job_000000000011", created_at=2.0)
    calls: list[str] = []

    def flaky(job_dir: Path, env: dict[str, str], should_stop: Callable[[], bool]) -> int:
        calls.append(job_dir.name)
        if len(calls) == 1:
            raise OSError("brak interpretera")  # ATRAPA awarii uruchomienia
        jobstate.update_state(job_dir, status="review", progress=100)
        return 0

    queue = JobQueue(store, flaky)
    queue.start()
    try:
        wait_until(lambda: status_of(store, "job_000000000011") == "review")
    finally:
        queue.stop()
    assert status_of(store, "job_000000000010") == "error"


# --- restart serwera ----------------------------------------------------------------------
def test_recovery_running_becomes_error_przerwano(store):
    make_job(store, "job_000000000020", status="running")
    counts = store.recover_after_restart()
    assert counts["interrupted"] == 1
    status, _, _, _, message = store.status_full("job_000000000020")
    assert status == "error" and message == "Przerwano."


def test_recovery_resumes_queued_one_by_one_in_created_at_order(store):
    make_job(store, "job_000000000032", status="queued", created_at=30.0)
    make_job(store, "job_000000000031", status="queued", created_at=10.0)
    make_job(store, "job_000000000033", status="running", created_at=5.0)
    counts = store.recover_after_restart()
    assert counts == {"interrupted": 1, "resumed": 2, "failed": 0}
    gate = threading.Event()
    launcher = FakeLauncher(gate)
    queue = JobQueue(store, launcher)
    queue.start()
    try:
        wait_until(lambda: launcher.order == ["job_000000000031"])
        time.sleep(0.1)
        assert launcher.max_active == 1  # start nie uruchamia wielu workerów naraz
        gate.set()
        wait_until(lambda: status_of(store, "job_000000000032") == "review")
    finally:
        gate.set()
        queue.stop()
    assert launcher.order == ["job_000000000031", "job_000000000032"]
    assert status_of(store, "job_000000000033") == "error"


def test_recovery_queued_without_input_is_error_and_logged_without_names(store, caplog):
    make_job(store, "job_000000000040", with_input=False)
    caplog.set_level(logging.DEBUG)
    counts = store.recover_after_restart()
    assert counts["failed"] == 1
    status, _, _, _, message = store.status_full("job_000000000040")
    assert status == "error" and message == jobstate.MSG_INPUT_MISSING
    assert "job_000000000040" in caplog.text and "queued without input" in caplog.text
    assert "Kowalski" not in caplog.text and SECRET_NAME not in caplog.text


def test_recovery_corrupt_record_is_error_and_persisted(store):
    directory = make_job(store, "job_000000000041")
    (directory / "job.json").write_text("", encoding="utf-8")
    assert store.recover_after_restart()["failed"] == 1
    assert jobstate.read_state(directory)["status"] == "error"
    assert store.next_queued() is None  # uszkodzone nie wraca do kolejki


def test_recovery_leaves_finished_jobs_alone(store):
    make_job(store, "job_000000000042", status="review")
    store.finish("job_000000000042", "published")
    make_job(store, "job_000000000043", status="review")
    assert store.recover_after_restart() == {"interrupted": 0, "resumed": 0, "failed": 0}
    assert status_of(store, "job_000000000042") == "published"
    assert status_of(store, "job_000000000043") == "review"


# --- worker (atrapa pipeline) -------------------------------------------------------------
@pytest.fixture
def worker_env_ready(store, monkeypatch, data):
    """ATRAPA: bez magazynu kluczy i bez rejestracji modułów; log workera w katalogu danych."""
    monkeypatch.setattr(worker, "_configure_security", lambda: None)
    import core.bootstrap

    monkeypatch.setattr(core.bootstrap, "register_all", lambda: {"video": False, "audio": False})
    root = logging.getLogger()
    before = list(root.handlers)
    yield
    for handler in list(root.handlers):
        if handler not in before:
            root.removeHandler(handler)
            handler.close()


def _fake_result(job_dir: Path):
    from core.pipeline import PipelineResult

    det = Detection("det_v0001", "face", 0, 400, (0.1, 0.1, 0.2, 0.2), 1, 0.9, None, "auto")
    return PipelineResult(
        output_path=job_dir / "output.mp4",
        detections=(det,),
        timings={},
        warnings=["video_stub"],
    )


def test_worker_reports_stages_and_writes_detections(store, worker_env_ready, monkeypatch):
    import core.pipeline

    job_id = "job_000000000050"
    directory = make_job(store, job_id)
    seen: list[tuple[str, int]] = []

    def fake_pipeline(source, config, profile, output_path, job_id, on_stage):  # ATRAPA
        assert Path(output_path).name == "output.mp4" and job_id == "job_000000000050"
        for stage in ("validate", "split", "video", "mux", "save_originals"):
            on_stage(stage)
            state = jobstate.read_state(directory)
            seen.append((state["stage"], state["progress"]))
        return _fake_result(directory)

    monkeypatch.setattr(core.pipeline, "run_pipeline", fake_pipeline)
    assert worker.run_job(directory) == 0
    progress = [p for _, p in seen]
    assert progress == sorted(progress) and 0 < progress[0] < progress[-1] < 100
    state = jobstate.read_state(directory)
    assert (state["status"], state["progress"], state["warnings"]) == (
        "review",
        100,
        ["video_stub"],
    )
    assert [d.id for d in store.detections(job_id)] == ["det_v0001"]


def test_worker_media_error_gives_polish_message_and_stack_only_in_log(
    store, worker_env_ready, monkeypatch, data
):
    import core.pipeline

    directory = make_job(store, "job_000000000051")

    def boom(*args, **kwargs):  # ATRAPA
        raise MediaError("video_failed", "Nie udało się przetworzyć obrazu.")

    monkeypatch.setattr(core.pipeline, "run_pipeline", boom)
    worker._setup_log(directory)
    assert worker.run_job(directory) == 1
    state_text = (directory / "state.json").read_text("utf-8")
    assert "Nie udało się przetworzyć obrazu." in state_text
    assert "Traceback" not in state_text and "File " not in state_text
    log = (data / "logs" / "worker-job_000000000051.log").read_text("utf-8")
    assert "Traceback" in log and SECRET_NAME not in log


def test_worker_unexpected_error_hides_details(store, worker_env_ready, monkeypatch, data):
    import core.pipeline

    directory = make_job(store, "job_000000000052")

    def boom(*args, **kwargs):  # ATRAPA
        raise RuntimeError("C:\\Users\\jan.kowalski\\tajne")

    monkeypatch.setattr(core.pipeline, "run_pipeline", boom)
    worker._setup_log(directory)
    assert worker.run_job(directory) == 1
    state = jobstate.read_state(directory)
    assert state["status"] == "error" and state["error_pl"] == jobstate.MSG_GENERIC_FAILURE
    assert "kowalski" not in (directory / "state.json").read_text("utf-8")
    assert "RuntimeError" in (data / "logs" / "worker-job_000000000052.log").read_text("utf-8")


def test_worker_missing_input_and_corrupt_record(store, worker_env_ready):
    no_input = make_job(store, "job_000000000053", with_input=False)
    assert worker.run_job(no_input) == 1
    assert jobstate.read_state(no_input)["error_pl"] == jobstate.MSG_INPUT_MISSING
    broken = make_job(store, "job_000000000054")
    (broken / "job.json").write_text("{", encoding="utf-8")
    assert worker.run_job(broken) == 1
    assert jobstate.read_state(broken)["error_pl"] == jobstate.MSG_RECORD_CORRUPT


@pytest.mark.skipif(not HAS_FFPROBE, reason="brak ffprobe w PATH")
def test_worker_damaged_media_file_gives_polish_error_with_real_validation(
    store, worker_env_ready, monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)  # pliki tymczasowe pipeline (data_dir z profilu) w katalogu testu
    directory = make_job(store, "job_000000000055")
    (directory / "input.mp4").write_bytes(b"\x00\x00\x00\x18ftypisom" + b"\xff" * 400)
    assert worker.run_job(directory) == 1
    state = jobstate.read_state(directory)
    assert state["status"] == "error" and state["error_pl"]
    assert "Traceback" not in state["error_pl"]
    assert store.detections("job_000000000055") == []


def test_worker_drops_passphrase_from_environment(monkeypatch):
    import security

    monkeypatch.setenv("ANON_MASTER_PASSPHRASE", "sekret-do-testu")
    seen: list[str | None] = []
    monkeypatch.setattr(
        security, "configure", lambda: seen.append(os.environ.get("ANON_MASTER_PASSPHRASE"))
    )
    worker._configure_security()
    assert seen == ["sekret-do-testu"]  # security je czyta ze środowiska...
    assert (
        "ANON_MASTER_PASSPHRASE" not in os.environ
    )  # ...a potem go nie ma (FFmpeg nie dziedziczy)


# --- hasło głównego klucza: tylko środowisko podprocesu -------------------------------------
def test_worker_gets_passphrase_only_in_env_not_in_argv(monkeypatch, tmp_path):
    captured: dict[str, object] = {}

    class FakeProc:
        def wait(self, timeout=None):
            return 0

    def fake_popen(args, **kwargs):  # ATRAPA podprocesu
        captured["args"], captured["kwargs"] = args, kwargs
        return FakeProc()

    monkeypatch.setattr(api_queue.subprocess, "Popen", fake_popen)
    monkeypatch.delenv("ANON_MASTER_PASSPHRASE", raising=False)
    api_queue.set_passphrase("sekret-do-testu")
    try:
        env = worker_env()
        api_queue.launch_worker(tmp_path / "job_000000000060", env, lambda: False)
    finally:
        api_queue.set_passphrase(None)
    args = captured["args"]
    assert isinstance(args, list)
    assert args[1:4] == ["-m", "src.core.worker", str(tmp_path / "job_000000000060")]
    assert all("sekret" not in str(a) for a in args)
    kwargs = captured["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs["env"]["ANON_MASTER_PASSPHRASE"] == "sekret-do-testu"
    assert kwargs["shell"] if "shell" in kwargs else True
    assert str(datadir.REPO_ROOT / "src") in kwargs["env"]["PYTHONPATH"]
    assert "ANON_MASTER_PASSPHRASE" not in os.environ  # nie wyciekło do procesu API


def test_worker_env_without_passphrase_has_no_key(monkeypatch):
    monkeypatch.delenv("ANON_MASTER_PASSPHRASE", raising=False)
    api_queue.set_passphrase(None)
    assert "ANON_MASTER_PASSPHRASE" not in worker_env()


# --- katalogi ---------------------------------------------------------------------------------
def test_data_dir_default_is_absolute_data_runtime(monkeypatch):
    monkeypatch.delenv("ANON_DATA_DIR", raising=False)
    path = datadir.job_data_dir()
    assert path.is_absolute() and path == (datadir.REPO_ROOT / "data" / "runtime").resolve()


def test_relative_data_dir_is_resolved_from_repo_root(monkeypatch):
    monkeypatch.setenv("ANON_DATA_DIR", "wlasne/dane")
    assert datadir.job_data_dir() == (datadir.REPO_ROOT / "wlasne" / "dane").resolve()


def test_security_dir_inside_data_dir_stops_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("ANON_DATA_DIR", str(tmp_path / "dane"))
    monkeypatch.setenv("ANON_SECURITY_DIR", str(tmp_path / "dane" / "storage"))
    with pytest.raises(datadir.DataDirError):
        datadir.ensure_layout()
    monkeypatch.setenv("ANON_SECURITY_DIR", str(tmp_path))  # odwrotnie: dane wewnątrz storage
    with pytest.raises(datadir.DataDirError):
        datadir.ensure_layout()
    monkeypatch.setenv("ANON_SECURITY_DIR", str(tmp_path / "storage"))
    assert datadir.ensure_layout() == (tmp_path / "dane").resolve()
