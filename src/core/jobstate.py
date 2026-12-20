"""Pliki zadania na dysku: zapis atomowy JSON i plik stanu workera.

Układ katalogu ``<dane>/jobs/<job_id>/``:

* ``input.<ext>``: wgrany plik (bez nazwy klienta).
* ``job.json``: rekord zadania, zapisuje go **API** (konfiguracja, nazwa, wersje podglądu).
* ``state.json``: wspólny stan zadania. Worker zapisuje postęp do przejścia w ``review``,
  potem API zapisuje decyzję redaktora. Kolejka obsługuje przerwane zadania.
* ``detections.json``: lista detekcji (worker po zakończeniu, potem API przy korekcie).
* ``output.<ext>``: wynik pipeline.

Pliki nie zawierają danych osobowych poza nazwą pliku w ``job.json`` (``display_name``).
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

READ_RETRIES = 10
READ_RETRY_SECONDS = 0.02
REPLACE_RETRIES = 100
JOB_ID_RE = re.compile(r"^job_[0-9a-f]{12}$")
JOB_FILE = "job.json"
STATE_FILE = "state.json"
DETECTIONS_FILE = "detections.json"

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_REVIEW = "review"
STATUS_ERROR = "error"
STATUS_PUBLISHED = "published"
STATUS_REJECTED = "rejected"
DECISIONS = frozenset({STATUS_PUBLISHED, STATUS_REJECTED})
JOB_STATUSES = DECISIONS | {STATUS_QUEUED, STATUS_RUNNING, STATUS_REVIEW, STATUS_ERROR}

MSG_INTERRUPTED = "Przerwano."
MSG_WORKER_DIED = "Przetwarzanie zostało nieoczekiwanie przerwane."
MSG_INPUT_MISSING = "Brak pliku wejściowego zadania."
MSG_RECORD_CORRUPT = "Rekord zadania jest uszkodzony."
MSG_GENERIC_FAILURE = "Przetwarzanie nie powiodło się. Szczegóły są w dzienniku serwera."


def _replace_with_retry(source: Path, target: Path) -> None:
    """``os.replace`` z ponowieniem: na Windows pada z ``PermissionError``, gdy ktoś czyta cel."""
    for attempt in range(REPLACE_RETRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == REPLACE_RETRIES - 1:
                raise
            time.sleep(READ_RETRY_SECONDS)


def atomic_write_json(path: Path, data: Any) -> None:
    """Zapis atomowy: plik tymczasowy w tym samym katalogu, fsync, ``os.replace``."""
    payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def read_json(path: Path) -> Any:
    """Wczytuje JSON; ``ValueError``/``OSError`` oznaczają brak lub uszkodzenie pliku.

    Na Windows ``os.replace`` w trakcie czytania daje chwilowy ``PermissionError``: ponawiamy."""
    for attempt in range(READ_RETRIES):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except PermissionError:
            if attempt == READ_RETRIES - 1:
                raise
            time.sleep(READ_RETRY_SECONDS)


def new_state(status: str = STATUS_QUEUED) -> dict[str, Any]:
    return {
        "status": status,
        "progress": 0,
        "stage": None,
        "warnings": [],
        "error_pl": None,
        "output": None,
        "rendered_version": 0,
    }


def read_state(job_dir: Path) -> dict[str, Any]:
    """Stan z dysku; uszkodzony lub brakujący plik daje stan ``error`` (nigdy wyjątek)."""
    try:
        data = read_json(job_dir / STATE_FILE)
        if not isinstance(data, dict) or data.get("status") not in JOB_STATUSES:
            raise ValueError("state")
        progress = data.get("progress", 0)
        data["progress"] = max(0, min(100, int(progress))) if isinstance(progress, int) else 0
        warnings = data.get("warnings", [])
        data["warnings"] = (
            [w for w in warnings if isinstance(w, str)] if isinstance(warnings, list) else []
        )
        return data
    except (OSError, ValueError, TypeError):
        broken = new_state(STATUS_ERROR)
        broken["error_pl"] = MSG_RECORD_CORRUPT
        return broken


def write_state(job_dir: Path, state: dict[str, Any]) -> None:
    atomic_write_json(job_dir / STATE_FILE, state)


def update_state(job_dir: Path, **changes: Any) -> dict[str, Any]:
    state = read_state(job_dir)
    state.update(changes)
    write_state(job_dir, state)
    return state
