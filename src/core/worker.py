"""Proces roboczy: ``python -m src.core.worker <job_dir>`` przetwarza jedno zadanie.

Tryb ``--render`` ponownie nakłada maski na oryginał wg aktualnych ``detections.json``.

Modele ML ładują się tylko tu, nigdy w procesie API. Postęp i wynik trafiają do ``state.json``
(zapisuje je wyłącznie worker), detekcje do ``detections.json``. Hasło główne magazynu
mapowań przychodzi w zmiennej środowiskowej podprocesu (``ANON_MASTER_PASSPHRASE``), nigdy
w argumentach; po skonfigurowaniu ``security`` jest usuwane ze środowiska workera, żeby nie
dziedziczył go FFmpeg.

Błąd to stan ``error`` z komunikatem po polsku. Stos wyjątku trafia wyłącznie do
``<dane>/logs/worker-<job_id>.log`` (poza repozytorium), bez nazwy pliku klienta i bez treści.
"""

from __future__ import annotations

import logging
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any

from core.config import JobConfig, load_profile
from core.errors import MediaError, ValidationError
from core.jobstate import (
    DETECTIONS_FILE,
    JOB_FILE,
    JOB_ID_RE,
    MSG_GENERIC_FAILURE,
    MSG_INPUT_MISSING,
    MSG_RECORD_CORRUPT,
    STATUS_ERROR,
    STATUS_REVIEW,
    STATUS_RUNNING,
    atomic_write_json,
    read_json,
    update_state,
)
from core.types import Detection

logger = logging.getLogger("worker")
perf_logger = logging.getLogger("perf")

# Postęp (0-100) ustawiany na początku etapu pipeline; wynik końcowy 100 daje status review.
STAGE_PROGRESS: dict[str, int] = {
    "validate": 3,
    "split": 8,
    "video": 15,
    "audio": 60,
    "mux": 90,
    "save_originals": 95,
}
ENV_PASS = "ANON_MASTER_PASSPHRASE"  # noqa: S105 (nazwa zmiennej, nie sekret)
_KEYSTORE_FAILED = "Nie udało się odczytać magazynu kluczy. Sprawdź hasło główne serwera."
_DETECTIONS_BAD = "Lista detekcji zadania jest uszkodzona. Render przerwano."


def _fail(job_dir: Path, message_pl: str) -> int:
    update_state(job_dir, status=STATUS_ERROR, error_pl=message_pl, stage=None)
    return 1


def _setup_log(job_dir: Path) -> None:
    logs = job_dir.parent.parent / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(logs / f"worker-{job_dir.name}.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.addHandler(handler)
    root.setLevel(logging.INFO)


def _find_input(job_dir: Path) -> Path | None:
    for path in sorted(job_dir.glob("input.*")):
        if path.is_file():
            return path
    return None


def _configure_security() -> None:
    import security

    try:
        security.configure()
    finally:
        os.environ.pop(ENV_PASS, None)  # nie dziedziczą go procesy potomne (FFmpeg)


def _load_record(job_dir: Path) -> tuple[dict[str, Any], JobConfig, str] | None:
    try:
        record = read_json(job_dir / JOB_FILE)
        config = JobConfig.from_dict(record["config"])
        job_id = str(record["job_id"])
        if job_id != job_dir.name or not JOB_ID_RE.match(job_id):
            raise ValueError("job id")
        return record, config, job_id
    except (OSError, ValueError, KeyError, TypeError, ValidationError):
        logger.error("job record unreadable")
        return None


def _read_detections(job_dir: Path) -> list[Detection]:
    path = job_dir / DETECTIONS_FILE
    if not path.exists():
        return []
    raw = read_json(path)
    if not isinstance(raw, list):
        raise ValidationError("detection_invalid", _DETECTIONS_BAD)
    return [Detection.from_dict(item) for item in raw]


def run_job(job_dir: Path) -> int:
    """Przetwarza zadanie; zwraca kod wyjścia (0 = review, 1 = error)."""
    started = time.perf_counter()
    loaded = _load_record(job_dir)
    if loaded is None:
        return _fail(job_dir, MSG_RECORD_CORRUPT)
    _record, config, job_id = loaded
    source = _find_input(job_dir)
    if source is None:
        logger.error("input missing job_id=%s", job_id)
        return _fail(job_dir, MSG_INPUT_MISSING)

    update_state(job_dir, status=STATUS_RUNNING, progress=1, stage=None, error_pl=None)
    try:
        _configure_security()
    except Exception:
        logger.error("security configure failed\n%s", traceback.format_exc())
        return _fail(job_dir, _KEYSTORE_FAILED)

    def on_stage(stage: str) -> None:
        update_state(job_dir, stage=stage, progress=STAGE_PROGRESS.get(stage, 1))

    try:
        from core import bootstrap
        from core.pipeline import run_pipeline

        bootstrap.register_all()
        result = run_pipeline(
            source,
            config,
            load_profile(),
            output_path=job_dir / f"output{source.suffix.lower()}",
            job_id=job_id,
            on_stage=on_stage,
        )
        items: list[dict[str, Any]] = [d.to_dict() for d in result.detections]
        atomic_write_json(job_dir / DETECTIONS_FILE, items)  # przed statusem review
        update_state(
            job_dir,
            status=STATUS_REVIEW,
            progress=100,
            stage=None,
            warnings=list(result.warnings),
            output=result.output_path.name,
            error_pl=None,
            rendered_version=0,
        )
    except (ValidationError, MediaError) as exc:
        logger.error("pipeline failed code=%s\n%s", exc.code, traceback.format_exc())
        return _fail(job_dir, exc.message_pl)
    except Exception:
        logger.error("worker failed\n%s", traceback.format_exc())
        return _fail(job_dir, MSG_GENERIC_FAILURE)
    perf_logger.info("perf stage=worker_total seconds=%.6f", time.perf_counter() - started)
    return 0


def run_render(job_dir: Path) -> int:
    """Ponownie nakłada maski na oryginał; 0 = review, 1 = error (stary wynik zostaje)."""
    started = time.perf_counter()
    loaded = _load_record(job_dir)
    if loaded is None:
        return _fail(job_dir, MSG_RECORD_CORRUPT)
    record, config, job_id = loaded
    source = _find_input(job_dir)
    if source is None:
        logger.error("input missing job_id=%s", job_id)
        return _fail(job_dir, MSG_INPUT_MISSING)
    try:
        detections = _read_detections(job_dir)
    except (OSError, ValueError, TypeError, ValidationError):
        logger.error("detections unreadable job_id=%s", job_id)
        return _fail(job_dir, _DETECTIONS_BAD)

    target = int(record.get("render_target_version", record.get("version", 0)))
    update_state(job_dir, status=STATUS_RUNNING, progress=1, stage=None, error_pl=None)
    try:
        _configure_security()
    except Exception:
        logger.error("security configure failed\n%s", traceback.format_exc())
        return _fail(job_dir, _KEYSTORE_FAILED)

    def on_stage(stage: str) -> None:
        update_state(job_dir, stage=stage, progress=STAGE_PROGRESS.get(stage, 1))

    output = job_dir / f"output{source.suffix.lower()}"
    try:
        from core import bootstrap
        from core.render import render_job

        bootstrap.register_all()
        result = render_job(
            job_id,
            source,
            output,
            detections,
            config,
            load_profile(),
            on_stage=on_stage,
        )
        update_state(
            job_dir,
            status=STATUS_REVIEW,
            progress=100,
            stage=None,
            warnings=list(result.warnings),
            output=result.output_path.name,
            error_pl=None,
            rendered_version=target,
        )
    except (ValidationError, MediaError) as exc:
        logger.error("render failed code=%s\n%s", exc.code, traceback.format_exc())
        return _fail(job_dir, exc.message_pl)
    except Exception:
        logger.error("render worker failed\n%s", traceback.format_exc())
        return _fail(job_dir, MSG_GENERIC_FAILURE)
    perf_logger.info("perf stage=worker_render seconds=%.6f", time.perf_counter() - started)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    render = False
    if args and args[-1] == "--render":
        render = True
        args = args[:-1]
    if len(args) != 1:
        print(
            "Użycie: python -m src.core.worker <katalog_zadania> [--render]",
            file=sys.stderr,
        )
        return 2
    job_dir = Path(args[0]).resolve()
    if not JOB_ID_RE.match(job_dir.name) or not job_dir.is_dir():
        print("Niepoprawny katalog zadania.", file=sys.stderr)
        return 2
    _setup_log(job_dir)
    return run_render(job_dir) if render else run_job(job_dir)


if __name__ == "__main__":
    raise SystemExit(main())
