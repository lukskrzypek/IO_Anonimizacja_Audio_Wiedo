"""Magazyn zadań i transmisji w pamięci: bezpieczny wątkowo, stan per zadanie.

Atrapa postępu liczy się z czasu od utworzenia zadania, nie z liczby odczytów, więc
odczyt (GET) nie zmienia stanu. Stany ``published``, ``rejected`` i ``error`` są końcowe.
"""

from __future__ import annotations

import secrets
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import HTTPException

from core.config import JobConfig

from .errors import api_error
from .schemas import Detection, DetectionCreate, DetectionUpdate, StreamStatusResponse

# (sekundy od utworzenia, status, postęp); atrapa kolejki do czasu prawdziwego pipeline.
PROGRESS_STAGES: tuple[tuple[float, str, int], ...] = (
    (0.0, "queued", 10),
    (2.0, "running", 40),
    (5.0, "running", 75),
    (8.0, "review", 100),
)
FINAL_STATES = frozenset({"published", "rejected", "error"})

# Atrapa renderu (CONTRACTS v0.4 pkt c): czas trwania ponownego nałożenia masek.
RENDER_MOCK_SECONDS = 3.0
# Statusy maskowane przy renderze; `rejected` nie jest maskowany.
MASKED_STATUSES = frozenset({"auto", "approved", "manual"})

# Wartości atrapy transmisji do czasu modułu stream.
STREAM_MOCK_LATENCY_MS = 8200
STREAM_MOCK_FPS = 24.0


@dataclass
class JobRecord:
    job_id: str
    created_at: float
    config: JobConfig
    display_name: str
    input_path: Path | None
    warnings: list[str]
    detections: list[Detection] = field(default_factory=list)
    manual_counter: int = 0
    final_state: str | None = None
    # v0.4: podgląd i render. `version` rośnie przy każdej zmianie detekcji przez redaktora.
    version: int = 0
    rendered_version: int = 0
    render_started_at: float | None = None
    render_target_version: int = 0
    render_masked: list[str] = field(default_factory=list)
    output_path: Path | None = None  # wynik run_pipeline, gdy już istnieje


@dataclass
class StreamRecord:
    stream_id: str
    config: JobConfig
    status: StreamStatusResponse
    detections: list[Detection] = field(default_factory=list)


def _not_found_job() -> HTTPException:
    return api_error(404, "NOT_FOUND", "Nie znaleziono zadania.")


class JobStore:
    """Zadania. Wszystkie metody biorą blokadę; zwracane obiekty to kopie."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self.clock = clock
        self._lock = threading.Lock()
        self._jobs: dict[str, JobRecord] = {}
        self._reserved: set[str] = set()

    # --- identyfikatory --------------------------------------------------------------------
    def reserve_id(self) -> str:
        """Nieprzewidywalne ``job_`` + 12 znaków hex; nie powtarza się."""
        with self._lock:
            while True:
                job_id = "job_" + secrets.token_hex(6)
                if job_id not in self._jobs and job_id not in self._reserved:
                    self._reserved.add(job_id)
                    return job_id

    def release_id(self, job_id: str) -> None:
        with self._lock:
            self._reserved.discard(job_id)

    def add(self, record: JobRecord) -> None:
        with self._lock:
            if record.job_id in self._jobs:
                raise RuntimeError("duplicate job id")
            self._reserved.discard(record.job_id)
            self._jobs[record.job_id] = record

    def clear(self) -> None:
        with self._lock:
            self._jobs.clear()
            self._reserved.clear()

    # --- odczyt ----------------------------------------------------------------------------
    def _get(self, job_id: str) -> JobRecord:
        record = self._jobs.get(job_id)
        if record is None:
            raise _not_found_job()
        self._settle(record)
        return record

    def _settle(self, record: JobRecord) -> None:
        """Domyka render, gdy minął jego czas (funkcja zegara; idempotentne, bez efektów GET)."""
        started = record.render_started_at
        if started is not None and self.clock() - started >= RENDER_MOCK_SECONDS:
            record.rendered_version = record.render_target_version
            record.render_started_at = None

    def _status(self, record: JobRecord) -> tuple[str, int]:
        if record.final_state is not None:
            return record.final_state, 100
        if record.render_started_at is not None:
            elapsed = self.clock() - record.render_started_at
            return "running", max(0, min(99, int(elapsed / RENDER_MOCK_SECONDS * 100)))
        elapsed = self.clock() - record.created_at
        status, progress = PROGRESS_STAGES[0][1], PROGRESS_STAGES[0][2]
        for after_s, name, value in PROGRESS_STAGES:
            if elapsed >= after_s:
                status, progress = name, value
        return status, progress

    def status(self, job_id: str) -> tuple[str, int, list[str]]:
        with self._lock:
            record = self._get(job_id)
            status, progress = self._status(record)
            return status, progress, list(record.warnings)

    def status_full(self, job_id: str) -> tuple[str, int, list[str], bool]:
        """Jak ``status`` plus ``preview_stale`` (zmiany detekcji od ostatniego renderu)."""
        with self._lock:
            record = self._get(job_id)
            status, progress = self._status(record)
            stale = record.version != record.rendered_version
            return status, progress, list(record.warnings), stale

    def preview_candidates(self, job_id: str) -> list[Path]:
        """Pliki podglądu wg priorytetu; 409, gdy status nie jest ``review`` ani ``published``."""
        with self._lock:
            record = self._get(job_id)
            status, _ = self._status(record)
            if status not in {"review", "published"}:
                raise api_error(
                    409,
                    "preview_unavailable",
                    "Podgląd jest dostępny dopiero w przeglądzie lub po publikacji.",
                )
            return [p for p in (record.output_path, record.input_path) if p is not None]

    def start_render(self, job_id: str) -> None:
        """``review`` -> ``running`` (atrapa); maskuje auto/approved/manual, nie rejected."""
        with self._lock:
            record = self._get(job_id)
            status, _ = self._status(record)
            if status != "review":
                raise api_error(
                    409,
                    "job_not_in_review",
                    "Ponowne nałożenie masek jest możliwe tylko w przeglądzie.",
                )
            record.render_started_at = self.clock()
            record.render_target_version = record.version
            record.render_masked = [d.id for d in record.detections if d.status in MASKED_STATUSES]

    @staticmethod
    def _copy(record: JobRecord) -> JobRecord:
        return JobRecord(
            job_id=record.job_id,
            created_at=record.created_at,
            config=record.config,
            display_name=record.display_name,
            input_path=record.input_path,
            warnings=list(record.warnings),
            detections=[d.model_copy(deep=True) for d in record.detections],
            manual_counter=record.manual_counter,
            final_state=record.final_state,
            version=record.version,
            rendered_version=record.rendered_version,
            render_started_at=record.render_started_at,
            render_target_version=record.render_target_version,
            render_masked=list(record.render_masked),
            output_path=record.output_path,
        )

    def snapshot(self, job_id: str) -> JobRecord:
        """Kopia rekordu (bez współdzielenia list)."""
        with self._lock:
            return self._copy(self._get(job_id))

    def snapshots(self) -> list[JobRecord]:
        with self._lock:
            return [self._copy(r) for r in self._jobs.values()]

    # --- maszyna stanów --------------------------------------------------------------------
    def finish(self, job_id: str, target: str) -> None:
        """``published`` albo ``rejected`` tylko ze stanu ``review``; końcowe są niezmienne."""
        with self._lock:
            record = self._get(job_id)
            current, _ = self._status(record)
            if current in FINAL_STATES:
                raise api_error(
                    409,
                    "job_finished",
                    "Zadanie jest już zakończone i nie można zmienić jego stanu.",
                )
            if current != "review":
                raise api_error(
                    409,
                    "job_not_in_review",
                    "Zadanie nie jest jeszcze gotowe do przeglądu.",
                )
            record.final_state = target

    # --- detekcje --------------------------------------------------------------------------
    def detections(self, job_id: str) -> list[Detection]:
        with self._lock:
            return [d.model_copy(deep=True) for d in self._get(job_id).detections]

    def add_detections(self, job_id: str, items: Iterable[Detection]) -> None:
        """Dla modułów przetwarzania (``det_v``/``det_a``)."""
        with self._lock:
            self._get(job_id).detections.extend(d.model_copy(deep=True) for d in items)

    def add_manual(self, job_id: str, payload: DetectionCreate) -> Detection:
        with self._lock:
            record = self._get(job_id)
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
            return det.model_copy(deep=True)

    def update_detection(self, job_id: str, det_id: str, payload: DetectionUpdate) -> Detection:
        with self._lock:
            record = self._get(job_id)
            for det in record.detections:
                if det.id == det_id:
                    if payload.status is not None:
                        det.status = payload.status
                    if payload.bbox is not None:
                        det.bbox = list(payload.bbox)
                    record.version += 1
                    return det.model_copy(deep=True)
        raise api_error(404, "DET_NOT_FOUND", "Nie znaleziono wykrycia.")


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
