"""API (FastAPI) zgodne z CONTRACTS v0.7. Przetwarzanie i render w procesie roboczym."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import os
import re
import shutil
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse

import core
import security
from core import bootstrap, datadir
from core.config import JobConfig, ProfileConfig, load_profile
from core.errors import MediaError, ValidationError
from core.restore import save_detection_mappings
from core.types import Detection as CoreDetection
from core.validation import validate_media

from .auth import CurrentSession, bearer_token, require_session
from .errors import api_error, register_error_handlers
from .middleware import add_security_headers
from .previews import PREVIEW_TTL_SECONDS, PREVIEWS, file_response, pick_preview_file
from .queue import JobQueue, get_passphrase
from .schemas import (
    Detection,
    DetectionCreate,
    DetectionUpdate,
    FileReport,
    JobStatus,
    JobStatusResponse,
    JobSummary,
    LoginRequest,
    PreviewLinkResponse,
    RestoreRequest,
    SessionResponse,
    StreamStartRequest,
    StreamStatusResponse,
)
from .store import JOBS, STREAMS, JobRecord
from .uploads import check_signature, receive_upload

logger = logging.getLogger(__name__)
perf_logger = logging.getLogger("perf")

BASE_DIR = Path(__file__).resolve().parent.parent
GUI_DIR = BASE_DIR / "gui"

# Jawna biała lista zasobów GUI (CONTRACTS v0.3 / prompt C1): nic spoza niej nie jest serwowane.
GUI_ASSETS: dict[str, str] = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "logic.js": "text/javascript; charset=utf-8",
    "styles.css": "text/css; charset=utf-8",
    "i18n_pl.json": "application/json; charset=utf-8",
}

JOB_ID_RE = re.compile(r"^job_[0-9a-f]{12}$")  # CONTRACTS v0.3 pkt d
MAX_RTSP_URL = 2048
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@")

_RESTORE_DENIED_PL = {
    "role_denied": "Brak uprawnień do odzyskiwania oryginałów (wymagana rola: authorized).",
    "totp_invalid": "Nieprawidłowy kod 2FA.",
    "totp_wait_next_code": "Ten kod został już użyty. Poczekaj na następny kod z aplikacji.",
    "account_locked": "Konto jest czasowo zablokowane.",
}


def _configure_security() -> None:
    """Konfiguruje ``security`` ze zmiennych środowiskowych, jeśli są ustawione.

    Gdy ich nie ma, moduł zostaje nieskonfigurowany, a endpointy z sesją odpowiadają 503.
    Błędne hasło główne przerywa start (ConfigError).
    """
    passphrase = get_passphrase()  # getpass z run_server.py albo ANON_MASTER_PASSPHRASE
    if os.environ.get("ANON_SECURITY_DIR") and passphrase:
        security.configure(passphrase=passphrase)
    else:
        logger.warning("security not configured: ANON_SECURITY_DIR/ANON_MASTER_PASSPHRASE unset")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.profile = load_profile()  # APP_PROFILE, domyślnie dev
    datadir.ensure_layout()  # DataDirError przerywa start (zły układ katalogów)
    _configure_security()
    # Rejestracja modułów tylko podpina funkcje (restore_original potrzebuje nakładania obrazu).
    # Modele ML ładują się leniwie przy pierwszym przetwarzaniu, tylko w workerze.
    app.state.modules = bootstrap.register_all()
    counts = JOBS.recover_after_restart()
    queue = JobQueue(JOBS)
    app.state.queue = queue
    queue.start()
    logger.info(
        "api start profile_device=%s interrupted=%d resumed=%d failed=%d",
        app.state.profile.device,
        counts["interrupted"],
        counts["resumed"],
        counts["failed"],
    )
    try:
        yield
    finally:
        queue.stop()


app = FastAPI(title="System Anonimizacji Wideo i Audio", version="0.7", lifespan=lifespan)
register_error_handlers(app)
add_security_headers(app)

# Wszystko poza /auth/login i zasobami GUI wymaga sesji Bearer (CONTRACTS v0.3 pkt d).
protected = APIRouter(dependencies=[Depends(require_session)])


def _profile(request: Request) -> ProfileConfig:
    profile: ProfileConfig = request.app.state.profile
    return profile


# --- konfiguracja zadania ----------------------------------------------------------------------
def parse_config(data: Any, photos_dir: Path) -> JobConfig:
    """``JobConfig.from_dict`` plus reguły API (v0.3 pkt i; zdjęcia tylko z katalogu profilu)."""
    if not isinstance(data, dict):
        raise ValidationError("config_invalid", "Konfiguracja zadania musi być obiektem.")
    try:
        config = JobConfig.from_dict(data)
    except (TypeError, ValueError):
        raise ValidationError(
            "config_invalid", "Konfiguracja zadania zawiera niepoprawne wartości."
        ) from None
    if config.voice_mode == "modify":
        raise ValidationError(
            "voice_mode_unavailable",
            "Zmiana głosu (modify) nie jest jeszcze dostępna. Użyj trybu mute.",
        )
    for name in config.reporter_photos:
        if (
            name in {".", ".."}
            or any(ch in name for ch in "/\\:")
            or not name.isprintable()
            or not (photos_dir / name).is_file()
        ):
            raise ValidationError(
                "reporter_photos_invalid",
                "Zdjęcia reportera muszą być nazwami plików z katalogu zdjęć "
                "(bez ścieżek) i muszą istnieć.",
            )
    return config


def _parse_config_json(raw: bytes | None, photos_dir: Path) -> JobConfig:
    if raw is None or not raw.strip():
        return parse_config({}, photos_dir)  # => scope_empty
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise ValidationError(
            "config_invalid", "Konfiguracja zadania nie jest poprawnym JSON."
        ) from None
    return parse_config(data, photos_dir)


# --- uwierzytelnianie --------------------------------------------------------------------------
@app.post("/auth/login", response_model=SessionResponse)
def login(payload: LoginRequest) -> SessionResponse:
    try:
        session = security.authenticate(payload.login, payload.password, payload.totp_code)
    except security.AuthenticationError:
        # Jeden komunikat dla każdej przyczyny; blokadę konta liczy security.
        raise api_error(401, "invalid_credentials", "Nieprawidłowe dane logowania.") from None
    role: Literal["editor", "authorized"] = (
        "authorized" if session.role == "authorized" else "editor"
    )
    return SessionResponse(token=session.token, user=session.login, role=role)


@protected.post("/auth/logout")
def logout(request: Request) -> dict[str, bool]:
    token = bearer_token(request)
    if token is not None:  # require_session już sprawdziło, że sesja istnieje
        security.logout(token)
        PREVIEWS.revoke_session(token)  # v0.4 pkt b: wylogowanie unieważnia tokeny podglądu
    return {"logged_out": True}


# --- zadania -----------------------------------------------------------------------------------
@protected.post("/jobs")
async def create_job(request: Request) -> dict[str, str]:
    """multipart: ``file`` (MP4/MOV/MP3) i ``config`` (JSON ``JobConfig``)."""
    profile = _profile(request)
    upload = await receive_upload(request, datadir.tmp_root(), profile.max_upload_bytes)
    perf_logger.info("perf stage=upload_write bytes=%d seconds=%.6f", upload.size, upload.seconds)
    job_id: str | None = None
    job_dir: Path | None = None
    done = False
    try:
        config = _parse_config_json(upload.config_raw, profile.photos_dir)
        assert upload.tmp_path is not None  # receive_upload gwarantuje plik
        check_signature(upload.tmp_path, upload.ext)
        job_id = JOBS.reserve_id()
        job_dir = JOBS.job_dir(job_id)
        job_dir.mkdir(parents=True)
        input_path = job_dir / f"input{upload.ext}"
        os.replace(upload.tmp_path, input_path)
        upload.tmp_path = None
        started = time.perf_counter()
        await asyncio.to_thread(validate_media, input_path)
        perf_logger.info("perf stage=validate_upload seconds=%.6f", time.perf_counter() - started)
        JOBS.add(
            JobRecord(
                job_id=job_id,
                created_at=JOBS.clock(),
                config=config,
                display_name=upload.display_name,
                input_path=input_path,
                warnings=[],  # ostrzeżenia o atrapach liczy worker (modele są tylko tam)
                status="queued",
                progress=0,
            )
        )
        done = True
    finally:
        if not done:
            upload.discard()
            if job_id is not None:
                JOBS.release_id(job_id)
            if job_dir is not None:
                shutil.rmtree(job_dir, ignore_errors=True)
    logger.info("job created job_id=%s bytes=%d", job_id, upload.size)
    queue: JobQueue | None = getattr(request.app.state, "queue", None)
    if queue is not None:
        queue.notify()
    return {"job_id": str(job_id)}


@protected.get("/jobs")
def list_jobs(
    status: JobStatus | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 50
) -> list[JobSummary]:
    """Wszyscy zalogowani użytkownicy widzą zadania całego zespołu."""
    started = time.perf_counter()
    jobs = JOBS.list_jobs(status, limit)
    perf_logger.info(
        "perf stage=list_jobs count=%d seconds=%.6f", len(jobs), time.perf_counter() - started
    )
    return jobs


@protected.get("/jobs/{job_id}", response_model=JobStatusResponse, response_model_exclude_none=True)
def get_job(job_id: str) -> JobStatusResponse:
    status, progress, warnings, stale, message = JOBS.status_full(job_id)  # czysty odczyt
    return JobStatusResponse.model_validate(
        {
            "job_id": job_id,
            "status": status,
            "progress": progress,
            "warnings": warnings,
            "preview_stale": stale,
            "message_pl": message,  # tylko dla status=error (None jest pomijane w odpowiedzi)
        }
    )


# --- podgląd i render (CONTRACTS v0.4 pkt b-d) ---------------------------------------------------
@protected.post("/jobs/{job_id}/preview-link", response_model=PreviewLinkResponse)
def create_preview_link(job_id: str, request: Request) -> PreviewLinkResponse:
    JOBS.status(job_id)  # 404 dla nieistniejącego zadania
    token = bearer_token(request)
    assert token is not None  # require_session już to sprawdziło
    ident = PREVIEWS.issue(job_id, token, JOBS.clock())
    return PreviewLinkResponse(url=f"/preview/{ident}", expires_in=PREVIEW_TTL_SECONDS)


@protected.post("/jobs/{job_id}/render", status_code=202)
def render_job(job_id: str, request: Request) -> dict[str, str]:
    JOBS.start_render(job_id)
    queue: JobQueue | None = getattr(request.app.state, "queue", None)
    if queue is not None:
        queue.notify()
    return {
        "job_id": job_id,
        "status": "running",
        "message_pl": "Rozpoczęto ponowne nakładanie masek na oryginał.",
    }


@protected.get("/jobs/{job_id}/detections", response_model=list[Detection])
def get_detections(job_id: str) -> list[Detection]:
    return JOBS.detections(job_id)


def _core_detection(item: Detection) -> CoreDetection:
    return CoreDetection.from_dict(item.model_dump())


def _drop_rejected_mappings(job_id: str, det_id: str) -> None:
    """Usuwa mapowania odrzuconej detekcji, gdy ``security.delete_mappings`` istnieje."""
    deleter = getattr(security, "delete_mappings", None)
    if deleter is None:
        # TODO(delete_mappings): security nie ma jeszcze kasowania; fragmenty zostają
        # zaszyfrowane w magazynie do retencji (FR-13). Manifest po renderze ich nie wskazuje.
        logger.info("delete_mappings unavailable job_id=%s det_id=%s", job_id, det_id)
        return
    keys = [det_id, *(f"{det_id}.p{index:04d}" for index in range(10_000))]
    deleter(job_id, keys)


@protected.patch("/jobs/{job_id}/detections/{det_id}", response_model=Detection)
def patch_detection(job_id: str, det_id: str, payload: DetectionUpdate) -> Detection:
    updated = JOBS.update_detection(job_id, det_id, payload)
    if payload.status == "rejected":
        _drop_rejected_mappings(job_id, det_id)
    return updated


@protected.post("/jobs/{job_id}/detections", response_model=Detection)
def add_manual_detection(job_id: str, payload: DetectionCreate) -> Detection:
    det = JOBS.add_manual(job_id, payload)
    record = JOBS.snapshot(job_id)
    source = record.input_path
    if source is None or not source.is_file():
        return det
    try:
        save_detection_mappings(job_id, source, [_core_detection(det)])
    except (ValidationError, MediaError) as exc:
        JOBS.rollback_manual(job_id, det.id)
        raise api_error(500, exc.code, exc.message_pl) from None
    except Exception:
        JOBS.rollback_manual(job_id, det.id)
        raise api_error(
            500,
            "originals_save_failed",
            "Nie udało się zapisać oryginalnych fragmentów. Zadanie przerwano.",
        ) from None
    return det


@protected.post("/jobs/{job_id}/approve")
def approve_job(job_id: str) -> dict[str, str]:
    JOBS.finish(job_id, "published")
    return {
        "job_id": job_id,
        "status": "published",
        "message_pl": "Materiał zatwierdzony i opublikowany.",
    }


@protected.post("/jobs/{job_id}/reject")
def reject_job(job_id: str) -> dict[str, str]:
    JOBS.finish(job_id, "rejected")
    return {
        "job_id": job_id,
        "status": "rejected",
        "message_pl": "Materiał odrzucony.",
    }


@protected.post("/jobs/{job_id}/restore")
def restore_original(
    job_id: str, payload: RestoreRequest, session: CurrentSession
) -> dict[str, Any]:
    """Odzyskanie oryginału: sesja → zadanie → wyłącznie ``core.restore_original``."""
    if not JOB_ID_RE.match(job_id):
        raise api_error(404, "NOT_FOUND", "Nie znaleziono zadania.")
    JOBS.status(job_id)  # 404 dla nieistniejącego zadania

    # CONTRACTS v0.4 pkt a: jedno źródło prawdy. API woła wyłącznie core.restore_original
    # (ona sama woła security.authorize_restore, potem odszyfrowuje i składa materiał).
    try:
        core.restore_original(session, job_id, payload.totp_code)
    except security.AuthorizationError as exc:  # rola lub sesja; wpis audytu robi security
        if exc.code == "session_invalid":
            raise api_error(
                401,
                "session_invalid",
                "Sesja wygasła lub jest nieprawidłowa. Zaloguj się ponownie.",
            ) from None
        raise api_error(403, "role_denied", _RESTORE_DENIED_PL["role_denied"]) from None
    except security.AuthenticationError as exc:  # zły lub zużyty kod 2FA, blokada konta
        code = exc.code if exc.code in _RESTORE_DENIED_PL else "totp_invalid"
        raise api_error(403, code, _RESTORE_DENIED_PL[code]) from None
    except ValidationError as exc:  # brak zapisanych oryginałów (restore_no_mapping)
        raise api_error(409, exc.code, exc.message_pl) from None
    except MediaError as exc:  # zmanipulowany blob, brak pliku, błąd ffmpeg: komunikat po polsku
        raise api_error(500, exc.code, exc.message_pl) from None
    # wyjątek innego typu => 500 z handlera; `restored: true` tylko po udanym wywołaniu
    return {
        "job_id": job_id,
        "restored": True,
        "message_pl": "Oryginał został odzyskany. Operacja jest zapisana w dzienniku audytu.",
    }


# --- raporty -----------------------------------------------------------------------------------
def _report(record: JobRecord) -> FileReport:
    dets = record.detections
    return FileReport(
        file=record.display_name,
        faces=sum(1 for d in dets if d.type == "face"),
        plates=sum(1 for d in dets if d.type == "plate"),
        text=sum(1 for d in dets if d.type == "text"),
        speech=sum(1 for d in dets if d.type in {"speech_pii", "voice"}),
        anonymized_total=sum(1 for d in dets if d.status != "rejected"),
    )


def csv_safe(value: object) -> str:
    """Zabezpieczenie przed wstrzyknięciem formuł: komórki z ``= + - @`` dostają apostrof."""
    text = str(value)
    if text.startswith(CSV_FORMULA_PREFIXES) or text[:1] in {"\t", "\r"}:
        return "'" + text
    return text


@protected.get("/jobs/{job_id}/report", response_model=FileReport)
def get_job_report(job_id: str) -> FileReport:
    return _report(JOBS.snapshot(job_id))


@protected.get("/reports/global")
def get_global_report(
    fmt: Annotated[Literal["json", "csv"], Query(alias="format")] = "json",
) -> Any:
    reports = [_report(r) for r in JOBS.snapshots()]
    if fmt == "csv":
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        writer.writerow(["file", "faces", "plates", "text", "speech", "anonymized_total"])
        for item in reports:
            writer.writerow(
                [
                    csv_safe(item.file),
                    item.faces,
                    item.plates,
                    item.text,
                    item.speech,
                    item.anonymized_total,
                ]
            )
        return PlainTextResponse(content=buffer.getvalue(), media_type="text/csv")
    return {"jobs_total": len(reports), "items": [r.model_dump() for r in reports]}


# --- transmisje --------------------------------------------------------------------------------
def _check_rtsp(url: str, field_name: str) -> None:
    bad = api_error(
        422,
        "rtsp_url_invalid",
        f"Adres {field_name} musi zaczynać się od rtsp:// i zawierać nazwę hosta.",
    )
    if len(url) > MAX_RTSP_URL or any(ord(ch) <= 32 or ord(ch) == 127 for ch in url):
        raise bad
    try:
        parts = urlsplit(url)
        _ = parts.port
    except ValueError:
        raise bad from None
    if parts.scheme != "rtsp" or not parts.hostname:
        raise bad


@protected.post("/streams")
def start_stream(payload: StreamStartRequest, request: Request) -> dict[str, str]:
    _check_rtsp(payload.rtsp_in, "rtsp_in")
    _check_rtsp(payload.rtsp_out, "rtsp_out")
    config = parse_config(payload.config, _profile(request).photos_dir)
    return {"stream_id": STREAMS.create(config)}  # adresów nie logujemy (mogą mieć hasło)


@protected.get("/streams/{stream_id}", response_model=StreamStatusResponse)
def get_stream_status(stream_id: str) -> StreamStatusResponse:
    return STREAMS.status(stream_id)


@protected.get("/streams/{stream_id}/detections", response_model=list[Detection])
def get_stream_detections(
    stream_id: str, since_ms: Annotated[int, Query(ge=0)] = 0
) -> list[Detection]:
    return STREAMS.detections(stream_id, since_ms)


@protected.post("/streams/{stream_id}/stop")
def stop_stream(stream_id: str) -> dict[str, str]:
    STREAMS.stop(stream_id)
    return {"stream_id": stream_id, "status": "stopped"}


app.include_router(protected)


# Publiczne, bo <video> nie wysyła Authorization: dostęp daje krótkotrwały token (v0.4 pkt b).
@app.get("/preview/{token}", include_in_schema=False)
def serve_preview(token: str, request: Request) -> Any:
    job_id = PREVIEWS.resolve(token, JOBS.clock())  # 403 / 410
    path = pick_preview_file(JOBS.preview_candidates(job_id))  # 409 poza review/published
    return file_response(path, request.headers.get("range"))


# Publiczne: strona GUI i jej zasoby (bez nich nie da się wyświetlić ekranu logowania).
@app.get("/", include_in_schema=False)
def serve_index() -> FileResponse:
    return FileResponse(GUI_DIR / "index.html", media_type=GUI_ASSETS["index.html"])


@app.get("/static/{name}", include_in_schema=False)
def serve_static(name: str) -> FileResponse:
    media_type = GUI_ASSETS.get(name)
    if media_type is None:  # np. __init__.py, __pycache__, dowolny inny plik
        raise api_error(404, "not_found", "Nie znaleziono zasobu.")
    return FileResponse(GUI_DIR / name, media_type=media_type)
