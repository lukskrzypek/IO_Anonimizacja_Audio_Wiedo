"""Kolejka zadań: jeden wątek, jedno zadanie naraz, worker jako podproces.

Kolejność wg ``created_at`` (też po restarcie: ``queued`` z dysku wznawiane jest po jednym).
Modele nie ładują się w procesie API; worker to ``python -m src.core.worker <job_dir>``.
Hasło główne trafia do workera wyłącznie w zmiennej środowiskowej podprocesu
(nie w argumentach); nie jest logowane ani zapisywane.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from core import datadir

from .store import JobStore

logger = logging.getLogger(__name__)

ENV_PASS = "ANON_MASTER_PASSPHRASE"  # noqa: S105 (nazwa zmiennej, nie sekret)
IDLE_POLL_SECONDS = 2.0
PROCESS_POLL_SECONDS = 0.5
MSG_SHUTDOWN = "Przerwano."

# Hasło wpisane przez getpass (scripts/run_server.py): tylko w pamięci procesu API.
_passphrase: str | None = None


def set_passphrase(value: str | None) -> None:
    global _passphrase
    _passphrase = value


def get_passphrase() -> str | None:
    return _passphrase if _passphrase else os.environ.get(ENV_PASS) or None


def worker_env() -> dict[str, str]:
    """Środowisko podprocesu: katalogi bezwzględne, ``src`` w ``PYTHONPATH``, hasło tylko tu."""
    env = dict(os.environ)
    env.pop(ENV_PASS, None)
    secret = get_passphrase()
    if secret:
        env[ENV_PASS] = secret
    env[datadir.ENV_DATA_DIR] = str(datadir.job_data_dir())
    security_dir = datadir.security_data_dir()
    if security_dir is not None:
        env[datadir.ENV_SECURITY_DIR] = str(security_dir)
    src = str(datadir.REPO_ROOT / "src")
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = src if not existing else os.pathsep.join([src, existing])
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def launch_worker(
    job_dir: Path,
    env: dict[str, str],
    should_stop: Callable[[], bool],
    extra_args: list[str] | None = None,
) -> int:
    """Uruchamia workera i czeka na jego koniec; przy zamykaniu serwera kończy proces."""
    command = [sys.executable, "-m", "src.core.worker", str(job_dir)]
    if extra_args:
        command.extend(extra_args)
    proc = subprocess.Popen(  # noqa: S603 (stałe argumenty, bez powłoki)
        command,
        cwd=datadir.REPO_ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    while True:
        try:
            return proc.wait(timeout=PROCESS_POLL_SECONDS)
        except subprocess.TimeoutExpired:
            if should_stop():
                proc.terminate()
                try:
                    return proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    return proc.wait()


class JobQueue:
    def __init__(
        self,
        store: JobStore,
        launcher: Callable[..., int] | None = None,
    ) -> None:
        self.store = store
        self._launcher = launcher
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="job-queue", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=30)
            self._thread = None

    def notify(self) -> None:
        self._wake.set()

    def _launch(self, job_dir: Path, extra_args: list[str] | None = None) -> int:
        launcher = self._launcher if self._launcher is not None else launch_worker
        try:
            return launcher(job_dir, worker_env(), self._stop.is_set, extra_args)
        except TypeError:
            return launcher(job_dir, worker_env(), self._stop.is_set)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                job_id = self.store.next_queued()
            except Exception:
                logger.exception("queue scan failed")
                job_id = None
            if job_id is None:
                self._wake.wait(timeout=IDLE_POLL_SECONDS)
                self._wake.clear()
                continue
            self._run_one(job_id)

    def _run_one(self, job_id: str) -> None:
        render = self.store.is_render(job_id)
        if not self.store.mark_running(job_id):
            return
        logger.info("worker start job_id=%s render=%s", job_id, render)
        extra = ["--render"] if render else None
        try:
            code = self._launch(self.store.job_dir(job_id), extra)
        except Exception as exc:  # np. brak interpretera; nie zatrzymuje kolejki
            logger.error("worker launch failed job_id=%s error=%s", job_id, type(exc).__name__)
            code = -1
        if self._stop.is_set():
            self.store.settle_after_worker(job_id, MSG_SHUTDOWN, render=render)
            return
        logger.info("worker end job_id=%s code=%d", job_id, code)
        self.store.settle_after_worker(job_id, render=render)
