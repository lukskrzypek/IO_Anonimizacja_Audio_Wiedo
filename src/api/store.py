"""Magazyn zadań (na dysku) i transmisji (w pamięci).

Zadanie żyje w ``<ANON_DATA_DIR>/jobs/<job_id>/`` (patrz ``core.jobstate``): ``job.json`` pisze API,
``state.json`` i ``detections.json`` pisze worker, potem redaktor przez API. Każdy odczyt
idzie z dysku, więc stan jest wspólny dla API i procesu roboczego i przeżywa restart serwera.
Odczyt (GET) niczego nie zapisuje. Stany ``published``, ``rejected`` i ``error`` są końcowe.

Render (``POST /jobs/{id}/render``) ustawia ``render_requested``; kolejka uruchamia workera
z ``--render``. ``rendered_version`` zapisuje worker w ``state.json``.
"""

from __future__ import annotations

import logging
import ntpath
import re
import secrets
import shutil
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from core import datadir, jobstate
from core.config import JobConfig
from core.errors import ValidationError

from .errors import api_error
from .schemas import Detection, DetectionCreate, DetectionUpdate, JobSummary, StreamStatusResponse

logger = logging.getLogger(__name__)

FINAL_STATES = jobstate.DECISIONS | {jobstate.STATUS_ERROR}

# Statusy maskowane przy renderze; `rejected` nie jest maskowany.
MASKED_STATUSES = frozenset({"auto", "approved", "manual"})

# Wartości atrapy transmisji do czasu modułu stream.
STREAM_MOCK_LATENCY_MS = 8200
STREAM_MOCK_FPS = 24.0

_CORRUPT_NAME = "(uszkodzone zadanie)"
_PUBLISH_FAILED = "Nie udało się zapisać opublikowanego wyniku."


@dataclass
class JobRecord:
    """Widok zadania złożony z ``job.json``, ``state.json`` i (na żądanie) ``detections.json``."""

    job_id: str
    created_at: float
    config: JobConfig
    display_name: str
    input_path: Path | None
    warnings: list[str]
    detections: list[Detection] = field(default_factory=list)
    manual_counter: int = 0
    # v0.4: podgląd i render. `version` rośnie przy każdej zmianie detekcji przez redaktora.
    version: int = 0
    rendered_version: int = 0
    render_requested: bool = False
    render_target_version: int = 0
    output_path: Path | None = None  # wynik run_pipeline / render, gdy już istnieje
    # wspólny stan zadania (state.json)
    status: str = "review"
    progress: int = 100
    stage: str | None = None
    error_pl: str | None = None


@dataclass
class StreamRecord:
    stream_id: str
    config: JobConfig
    status: StreamStatusResponse
    detections: list[Detection] = field(default_factory=list)


def _not_found_job() -> HTTPException:
    return api_error(404, "NOT_FOUND", "Nie znaleziono zadania.")


def _placeholder_config() -> JobConfig:
    return JobConfig(scope=("face",))


def _safe_publish_name(display_name: str, suffix: str) -> str:
    name = Path(display_name).name
    if not name or name in {".", ".."} or any(ch in name for ch in "/\\:"):
        return f"wynik{suffix}"
    return name


class JobStore:
    """Zadania na dysku. Wszystkie metody biorą blokadę; zwracane obiekty to kopie."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._reserved: set[str] = set()

    # --- ścieżki ---------------------------------------------------------------------------
    @staticmethod
    def jobs_dir() -> Path:
        return datadir.jobs_root()

    def job_dir(self, job_id: str) -> Path:
        return self.jobs_dir() / job_id

    # --- identyfikatory --------------------------------------------------------------------
    def reserve_id(self) -> str:
        """Nieprzewidywalne ``job_`` + 12 znaków hex; nie powtarza się."""
        with self._lock:
            while True:
                job_id = "job_" + secrets.token_hex(6)
                if job_id not in self._reserved and not self.job_dir(job_id).exists():
                    self._reserved.add(job_id)
                    return job_id

    def release_id(self, job_id: str) -> None:
        with self._lock:
            self._reserved.discard(job_id)

    def clear(self) -> None:
        """Czyści tylko rezerwacje; zadania są na dysku (testy izolują je katalogiem danych)."""
        with self._lock:
            self._reserved.clear()

    # --- zapis i odczyt plików -------------------------------------------------------------
    @staticmethod
    def _meta(record: JobRecord) -> dict[str, Any]:
        return {
            "job_id": record.job_id,
            "created_at": record.created_at,
            "config": record.config.to_dict(),
            "display_name": record.display_name,
            "manual_counter": record.manual_counter,
            "version": record.version,
            "rendered_version": record.rendered_version,
            "render_requested": record.render_requested,
            "render_target_version": record.render_target_version,
        }

    def _write_meta(self, record: JobRecord) -> None:
        jobstate.atomic_write_json(
            self.job_dir(record.job_id) / jobstate.JOB_FILE, self._meta(record)
        )

    def _write_detections(self, job_id: str, items: list[Detection]) -> None:
        jobstate.atomic_write_json(
            self.job_dir(job_id) / jobstate.DETECTIONS_FILE, [d.model_dump() for d in items]
        )

    def _read_detections(self, job_id: str) -> list[Detection]:
        path = self.job_dir(job_id) / jobstate.DETECTIONS_FILE
        if not path.exists():
            return []
        try:
            raw = jobstate.read_json(path)
            return [Detection.model_validate(item) for item in raw]
        except (OSError, ValueError, TypeError):
            logger.error("detections unreadable job_id=%s", job_id)
            return []

    def add(self, record: JobRecord) -> None:
        """Tworzy pliki zadania (``job.json``, ``state.json``, ``detections.json``)."""
        with self._lock:
            directory = self.job_dir(record.job_id)
            if (directory / jobstate.JOB_FILE).exists():
                raise RuntimeError("duplicate job id")
            directory.mkdir(parents=True, exist_ok=True)
            state = jobstate.new_state(record.status)
            state.update(
                progress=record.progress,
                stage=record.stage,
                warnings=list(record.warnings),
                error_pl=record.error_pl,
                output=None if record.output_path is None else str(record.output_path),
                rendered_version=record.rendered_version,
            )
            self._write_detections(record.job_id, record.detections)
            jobstate.write_state(directory, state)
            self._write_meta(record)  # na końcu: istnienie job.json = zadanie jest kompletne
            self._reserved.discard(record.job_id)

    def _load(self, job_id: str, *, detections: bool = False) -> JobRecord:
        """Rekord z dysku. ``rendered_version`` pochodzi ze ``state.json`` (pisze worker)."""
        if not jobstate.JOB_ID_RE.match(job_id):
            raise _not_found_job()
        directory = self.job_dir(job_id)
        if not directory.is_dir():
            raise _not_found_job()
        state = jobstate.read_state(directory)
        try:
            meta = jobstate.read_json(directory / jobstate.JOB_FILE)
            config = JobConfig.from_dict(meta["config"])
            record = JobRecord(
                job_id=job_id,
                created_at=float(meta["created_at"]),
                config=config,
                display_name=str(meta["display_name"]),
                input_path=None,
                warnings=[],
                manual_counter=int(meta.get("manual_counter", 0)),
                version=int(meta.get("version", 0)),
                rendered_version=int(meta.get("rendered_version", 0)),
                render_requested=bool(meta.get("render_requested", False)),
                render_target_version=int(meta.get("render_target_version", 0)),
            )
        except (OSError, ValueError, KeyError, TypeError, ValidationError):
            state = jobstate.new_state(jobstate.STATUS_ERROR)
            state["error_pl"] = jobstate.MSG_RECORD_CORRUPT
            record = JobRecord(
                job_id=job_id,
                created_at=self._mtime(directory),
                config=_placeholder_config(),
                display_name=_CORRUPT_NAME,
                input_path=None,
                warnings=[],
            )
        record.status = str(state["status"])
        record.progress = int(state["progress"])
        record.stage = state.get("stage")
        record.error_pl = state.get("error_pl")
        record.warnings = list(state["warnings"])
        raw_rendered = state.get("rendered_version")
        if isinstance(raw_rendered, int) and not isinstance(raw_rendered, bool):
            record.rendered_version = raw_rendered
        record.input_path = self._find_input(directory)
        output = state.get("output")
        if isinstance(output, str) and output:
            record.output_path = directory / output  # ścieżka bezwzględna zastępuje katalog
        if detections:
            record.detections = self._read_detections(job_id)
        return record

    @staticmethod
    def _mtime(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    @staticmethod
    def _find_input(directory: Path) -> Path | None:
        for path in sorted(directory.glob("input.*")):
            if path.is_file():
                return path
        return None

    def _preview_stale(self, record: JobRecord) -> bool:
        return record.version != record.rendered_version

    # --- odczyt ----------------------------------------------------------------------------
    def status(self, job_id: str) -> tuple[str, int, list[str]]:
        with self._lock:
            record = self._load(job_id)
            return record.status, record.progress, list(record.warnings)

    def status_full(self, job_id: str) -> tuple[str, int, list[str], bool, str | None]:
        """Jak ``status`` plus ``preview_stale`` i komunikat błędu (tylko dla ``error``)."""
        with self._lock:
            record = self._load(job_id)
            return (
                record.status,
                record.progress,
                list(record.warnings),
                self._preview_stale(record),
                record.error_pl if record.status == "error" else None,
            )

    def list_jobs(self, status: str | None, limit: int) -> list[JobSummary]:
        """Lista dla zespołu, bez detekcji, ścieżek ani pełnej konfiguracji."""
        with self._lock:
            root = self.jobs_dir()
            if not root.is_dir():
                return []
            records = []
            for path in root.iterdir():
                if (
                    not jobstate.JOB_ID_RE.fullmatch(path.name)
                    or not (path / jobstate.JOB_FILE).is_file()
                ):
                    continue  # upload nie opublikował jeszcze metadanych
                record = self._load(path.name)
                if status is None or record.status == status:
                    records.append(record)
            records.sort(key=lambda r: (r.created_at, r.job_id), reverse=True)
            return [self._summary(record) for record in records[:limit]]

    def _summary(self, record: JobRecord) -> JobSummary:
        directory = self.job_dir(record.job_id)
        return JobSummary.model_validate(
            {
                "job_id": record.job_id,
                "display_name": ntpath.basename(record.display_name),
                "status": record.status,
                "progress": record.progress,
                "created_at": record.created_at,
                "updated_at": max(
                    record.created_at,
                    self._mtime(directory / jobstate.JOB_FILE),
                    self._mtime(directory / jobstate.STATE_FILE),
                ),
                "language": record.config.language,
                "scope": record.config.scope,
                "warnings": [w for w in record.warnings if re.fullmatch(r"[a-z0-9_]+", w)],
                "preview_stale": self._preview_stale(record),
            }
        )

    def preview_candidates(self, job_id: str) -> list[Path]:
        """Plik wynikowy; po publikacji kopia z ``published/``. 409 poza review/published."""
        with self._lock:
            record = self._load(job_id)
            if record.status not in {"review", "published"}:
                raise api_error(
                    409,
                    "preview_unavailable",
                    "Podgląd jest dostępny dopiero w przeglądzie lub po publikacji.",
                )
            published = self._published_media(record)
            if published is not None:
                return [published]
            return [record.output_path] if record.output_path is not None else []

    def _published_media(self, record: JobRecord) -> Path | None:
        folder = datadir.published_root() / record.job_id
        if not folder.is_dir():
            return None
        suffix = ""
        if record.output_path is not None:
            suffix = record.output_path.suffix
        elif record.input_path is not None:
            suffix = record.input_path.suffix
        named = folder / _safe_publish_name(record.display_name, suffix or ".mp4")
        if named.is_file():
            return named
        for path in sorted(folder.iterdir()):
            if path.is_file() and path.suffix.lower() in {".mp4", ".mov", ".mp3"}:
                return path
        return None

    def snapshot(self, job_id: str) -> JobRecord:
        """Kopia rekordu z detekcjami."""
        with self._lock:
            return self._load(job_id, detections=True)

    def snapshots(self) -> list[JobRecord]:
        with self._lock:
            root = self.jobs_dir()
            if not root.is_dir():
                return []
            ids = sorted(p.name for p in root.iterdir() if jobstate.JOB_ID_RE.match(p.name))
            return [self._load(job_id, detections=True) for job_id in ids]

    # --- maszyna stanów --------------------------------------------------------------------
    def start_render(self, job_id: str) -> None:
        """``review`` -> ``running``; kolejka uruchomi workera ``--render``."""
        with self._lock:
            record = self._load(job_id, detections=True)
            if record.status != "review":
                raise api_error(
                    409,
                    "job_not_in_review",
                    "Ponowne nałożenie masek jest możliwe tylko w przeglądzie.",
                )
            record.render_requested = True
            record.render_target_version = record.version
            self._write_meta(record)
            jobstate.update_state(
                self.job_dir(job_id),
                status=jobstate.STATUS_RUNNING,
                progress=0,
                stage=None,
                error_pl=None,
            )

    def is_render(self, job_id: str) -> bool:
        with self._lock:
            return self._load(job_id).render_requested

    def settle_render(self, job_id: str) -> None:
        """Po workerze renderu: zdejmij flagę, gdy worker wrócił do ``review``."""
        with self._lock:
            record = self._load(job_id)
            if not record.render_requested:
                return
            if record.status == jobstate.STATUS_REVIEW:
                record.render_requested = False
                self._write_meta(record)

    def finish(self, job_id: str, target: str) -> None:
        """``published`` albo ``rejected`` tylko ze stanu ``review``; końcowe są niezmienne."""
        with self._lock:
            record = self._load(job_id, detections=True)
            current = record.status
            if current in FINAL_STATES:
                raise api_error(
                    409,
                    "job_finished",
                    "Zadanie jest już zakończone i nie można zmienić jego stanu.",
                )
            if target == "published" and current == "running" and record.render_requested:
                raise api_error(
                    409,
                    "render_in_progress",
                    "Trwa nakładanie masek. Poczekaj na zakończenie renderowania.",
                )
            if current != "review":
                raise api_error(
                    409,
                    "job_not_in_review",
                    "Zadanie nie jest jeszcze gotowe do przeglądu.",
                )
            if target == "published":
                if self._preview_stale(record):
                    raise api_error(
                        409,
                        "preview_stale",
                        "Zmiany nie są jeszcze zastosowane w podglądzie. "
                        "Najpierw wybierz „Zastosuj zmiany”.",
                    )
                self._publish(record)
            jobstate.update_state(self.job_dir(job_id), status=target, progress=100)

    def _publish(self, record: JobRecord) -> None:
        source = record.output_path
        if source is None or not source.is_file():
            return
        folder = datadir.published_root() / record.job_id
        try:
            folder.mkdir(parents=True, exist_ok=True)
            dest = folder / _safe_publish_name(record.display_name, source.suffix)
            shutil.copy2(source, dest)
            report = {
                "file": record.display_name,
                "faces": sum(1 for d in record.detections if d.type == "face"),
                "plates": sum(1 for d in record.detections if d.type == "plate"),
                "text": sum(1 for d in record.detections if d.type == "text"),
                "speech": sum(1 for d in record.detections if d.type in {"speech_pii", "voice"}),
                "anonymized_total": sum(1 for d in record.detections if d.status != "rejected"),
            }
            jobstate.atomic_write_json(folder / "report.json", report)
        except OSError as exc:
            logger.error("publish failed job_id=%s error=%s", record.job_id, type(exc).__name__)
            raise api_error(500, "publish_failed", _PUBLISH_FAILED) from exc

    # --- praca kolejki (patrz api.queue) ---------------------------------------------------
    def next_queued(self) -> str | None:
        """Najstarsze ``queued`` albo zadanie z ``render_requested`` (wg ``created_at``)."""
        with self._lock:
            root = self.jobs_dir()
            if not root.is_dir():
                return None
            waiting: list[tuple[float, str]] = []
            for path in root.iterdir():
                if not jobstate.JOB_ID_RE.match(path.name):
                    continue
                record = self._load(path.name)
                if record.status == jobstate.STATUS_QUEUED:
                    waiting.append((record.created_at, record.job_id))
                elif record.render_requested and record.status in {
                    jobstate.STATUS_REVIEW,
                    jobstate.STATUS_RUNNING,
                }:
                    waiting.append((record.created_at, record.job_id))
            return min(waiting)[1] if waiting else None

    def mark_running(self, job_id: str) -> bool:
        """Nie wznawiaj renderu, jeśli po next_queued() redaktor zakończył zadanie."""
        with self._lock:
            directory = self.job_dir(job_id)
            state = jobstate.read_state(directory)
            if state["status"] in FINAL_STATES:
                return False
            state.update(status=jobstate.STATUS_RUNNING, progress=0, stage=None, error_pl=None)
            jobstate.write_state(directory, state)
            return True

    def mark_error(self, job_id: str, message_pl: str) -> None:
        with self._lock:
            jobstate.update_state(
                self.job_dir(job_id),
                status=jobstate.STATUS_ERROR,
                error_pl=message_pl,
                stage=None,
            )

    def settle_after_worker(
        self,
        job_id: str,
        message_pl: str = jobstate.MSG_WORKER_DIED,
        *,
        render: bool = False,
    ) -> None:
        """Worker zakończył proces: jeśli stan nie jest końcowy, to padł bez raportu.

        ``render=True`` tylko dla przebiegu ``--render``. Settle pierwszego pipeline
        nie może zdjąć ``render_requested``, gdy redaktor zdążył zlecić render
        zanim proces roboczy zdążył wyjść (wyścig: review → POST /render → settle).
        """
        with self._lock:
            directory = self.job_dir(job_id)
            record = self._load(job_id)
            state = jobstate.read_state(directory)
            if render:
                if state["status"] == jobstate.STATUS_REVIEW:
                    record.render_requested = False
                    self._write_meta(record)
                    return
                if state["status"] in {jobstate.STATUS_QUEUED, jobstate.STATUS_RUNNING}:
                    jobstate.update_state(
                        directory,
                        status=jobstate.STATUS_REVIEW,
                        progress=100,
                        stage=None,
                        error_pl=None,
                    )
                    record.render_requested = False
                    self._write_meta(record)
                    logger.error("render worker ended without final state job_id=%s", job_id)
                return
            if record.render_requested:
                return
            if state["status"] in {jobstate.STATUS_QUEUED, jobstate.STATUS_RUNNING}:
                jobstate.update_state(
                    directory,
                    status=jobstate.STATUS_ERROR,
                    error_pl=message_pl,
                    stage=None,
                )
                logger.error("worker ended without final state job_id=%s", job_id)

    def recover_after_restart(self) -> dict[str, int]:
        """Po restarcie: ``running`` -> error „Przerwano.”; przerwany render wraca do ``review``.

        ``queued`` zostaje (wznawia kolejka). ``queued`` bez pliku wejściowego albo z
        uszkodzonym rekordem dostaje ``error``.
        """
        counts = {"interrupted": 0, "resumed": 0, "failed": 0}
        with self._lock:
            root = self.jobs_dir()
            if not root.is_dir():
                return counts
            for path in sorted(root.iterdir()):
                if not (jobstate.JOB_ID_RE.match(path.name) and path.is_dir()):
                    continue
                record = self._load(path.name)
                if record.status in jobstate.DECISIONS:
                    continue
                if record.status == jobstate.STATUS_REVIEW:
                    # v0.6 zapisywała decyzję tylko w job.json. Najpierw utrwal ją w stanie.
                    meta = jobstate.read_json(path / jobstate.JOB_FILE)
                    decision = meta.pop("final_state", None)
                    if isinstance(decision, str) and decision in jobstate.DECISIONS:
                        jobstate.update_state(path, status=decision, progress=100)
                        jobstate.atomic_write_json(path / jobstate.JOB_FILE, meta)
                        continue
                corrupt = record.display_name == _CORRUPT_NAME
                if record.status == jobstate.STATUS_RUNNING:
                    if record.render_requested:
                        jobstate.update_state(
                            path,
                            status=jobstate.STATUS_REVIEW,
                            progress=100,
                            stage=None,
                            error_pl=None,
                        )
                        logger.warning(
                            "recovery: interrupted render -> review job_id=%s", path.name
                        )
                        counts["resumed"] += 1
                    else:
                        jobstate.update_state(
                            path, status=jobstate.STATUS_ERROR, error_pl="Przerwano.", stage=None
                        )
                        logger.warning("recovery: running -> error job_id=%s", path.name)
                        counts["interrupted"] += 1
                elif record.status == jobstate.STATUS_QUEUED:
                    if record.input_path is None:
                        jobstate.update_state(
                            path,
                            status=jobstate.STATUS_ERROR,
                            error_pl=jobstate.MSG_INPUT_MISSING,
                        )
                        logger.error("recovery: queued without input job_id=%s", path.name)
                        counts["failed"] += 1
                    else:
                        counts["resumed"] += 1
                elif record.render_requested and record.status == jobstate.STATUS_REVIEW:
                    counts["resumed"] += 1
                elif corrupt:
                    jobstate.update_state(
                        path, status=jobstate.STATUS_ERROR, error_pl=jobstate.MSG_RECORD_CORRUPT
                    )
                    logger.error("recovery: corrupt record job_id=%s", path.name)
                    counts["failed"] += 1
        return counts

    # --- detekcje --------------------------------------------------------------------------
    def detections(self, job_id: str) -> list[Detection]:
        with self._lock:
            self._load(job_id)  # 404 dla nieistniejącego
            return self._read_detections(job_id)

    def add_detections(self, job_id: str, items: Iterable[Detection]) -> None:
        """Dla modułów przetwarzania i testów (``det_v``/``det_a``)."""
        with self._lock:
            self._load(job_id)
            current = self._read_detections(job_id)
            current.extend(d.model_copy(deep=True) for d in items)
            self._write_detections(job_id, current)

    def add_manual(self, job_id: str, payload: DetectionCreate) -> Detection:
        with self._lock:
            record = self._load(job_id, detections=True)
            record.manual_counter += 1
            det = Detection(
                id=f"det_m{record.manual_counter:04d}",
                type=payload.type,
                start_ms=payload.start_ms,
                end_ms=payload.end_ms,
                bbox=payload.bbox,
                confidence=1.0,
                label=payload.label,
                status="manual",
            )
            record.detections.append(det)
            record.version += 1
            self._write_detections(job_id, record.detections)
            self._write_meta(record)
            return det.model_copy(deep=True)

    def rollback_manual(self, job_id: str, det_id: str) -> None:
        """Cofa ostatnią maskę ręczną, gdy zapis mapowania się nie powiódł."""
        with self._lock:
            record = self._load(job_id, detections=True)
            kept = [d for d in record.detections if d.id != det_id]
            if len(kept) == len(record.detections):
                return
            record.detections = kept
            record.manual_counter = max(0, record.manual_counter - 1)
            record.version = max(0, record.version - 1)
            self._write_detections(job_id, record.detections)
            self._write_meta(record)

    def update_detection(self, job_id: str, det_id: str, payload: DetectionUpdate) -> Detection:
        with self._lock:
            record = self._load(job_id, detections=True)
            for det in record.detections:
                if det.id == det_id:
                    if payload.status is not None:
                        det.status = payload.status
                    if payload.bbox is not None:
                        det.bbox = list(payload.bbox)
                    record.version += 1
                    self._write_detections(job_id, record.detections)
                    self._write_meta(record)
                    return det.model_copy(deep=True)
        raise api_error(404, "DET_NOT_FOUND", "Nie znaleziono wykrycia.")

    def remove_dir(self, job_id: str) -> None:
        """Sprzątanie po nieudanym utworzeniu zadania."""
        shutil.rmtree(self.job_dir(job_id), ignore_errors=True)


class StreamStore:
    """Transmisje: stan per transmisja, odczyty zwracają kopie."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._streams: dict[str, StreamRecord] = {}

    def create(self, config: JobConfig) -> str:
        with self._lock:
            while True:
                stream_id = "stream_" + secrets.token_hex(8)
                if stream_id not in self._streams:
                    break
            self._streams[stream_id] = StreamRecord(
                stream_id=stream_id,
                config=config,
                status=StreamStatusResponse(
                    status="running",
                    latency_ms=STREAM_MOCK_LATENCY_MS,
                    fps=STREAM_MOCK_FPS,
                    detections_total=0,
                    error=None,
                ),
            )
            return stream_id

    def clear(self) -> None:
        with self._lock:
            self._streams.clear()

    def _get(self, stream_id: str) -> StreamRecord:
        record = self._streams.get(stream_id)
        if record is None:
            raise api_error(404, "NOT_FOUND", "Nie znaleziono transmisji.")
        return record

    def status(self, stream_id: str) -> StreamStatusResponse:
        with self._lock:
            return self._get(stream_id).status.model_copy()

    def detections(self, stream_id: str, since_ms: int) -> list[Detection]:
        with self._lock:
            return [
                d.model_copy(deep=True)
                for d in self._get(stream_id).detections
                if d.start_ms >= since_ms
            ]

    def add_detections(self, stream_id: str, items: Iterable[Detection]) -> None:
        with self._lock:
            record = self._get(stream_id)
            record.detections.extend(d.model_copy(deep=True) for d in items)
            record.status.detections_total = len(record.detections)

    def stop(self, stream_id: str) -> None:
        with self._lock:
            self._get(stream_id).status.status = "stopped"


JOBS = JobStore()
STREAMS = StreamStore()
