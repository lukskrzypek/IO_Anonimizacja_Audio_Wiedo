import copy
import json
import logging
import os
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.responses import FileResponse, PlainTextResponse
from starlette.datastructures import UploadFile

import core
import security
from core import bootstrap
from core.config import load_profile

from .auth import CurrentSession, bearer_token, require_session
from .errors import api_error, register_error_handlers
from .middleware import add_security_headers
from .mock_data import MOCK_DETECTIONS, MOCK_REPORT, MOCK_STREAM_STATUS
from .schemas import (
    Detection,
    DetectionCreate,
    DetectionUpdate,
    FileReport,
    JobConfig,
    JobStatusResponse,
    LoginRequest,
    RestoreRequest,
    SessionResponse,
    StreamStartRequest,
    StreamStatusResponse,
)

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
GUI_DIR = BASE_DIR / "gui"

# Jawna biała lista zasobów GUI (CONTRACTS v0.3 / prompt C1): nic spoza niej nie jest serwowane.
GUI_ASSETS: dict[str, str] = {
    "index.html": "text/html; charset=utf-8",
    "app.js": "text/javascript; charset=utf-8",
    "styles.css": "text/css; charset=utf-8",
    "i18n_pl.json": "application/json; charset=utf-8",
}

JOB_ID_RE = re.compile(r"^job_[0-9a-f]{12}$")  # CONTRACTS v0.3 pkt d

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".wav", ".mp3"}
MAX_FILE_SIZE_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB

STATE: dict[str, Any] = {
    "jobs": {
        "job_001": {
            "status": "review",
            "progress": 100,
            "poll_step": 4,
            "detections": copy.deepcopy(MOCK_DETECTIONS["job_001"]),
        }
    },
    "streams": {
        "stream_001": MOCK_STREAM_STATUS.model_copy(),
    },
}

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
    if os.environ.get("ANON_SECURITY_DIR") and os.environ.get("ANON_MASTER_PASSPHRASE"):
        security.configure()
    else:
        logger.warning("security not configured: ANON_SECURITY_DIR/ANON_MASTER_PASSPHRASE unset")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.profile = load_profile()  # APP_PROFILE, domyślnie dev
    _configure_security()
    app.state.modules = bootstrap.register_all()
    logger.info("api start profile_device=%s", app.state.profile.device)
    yield


app = FastAPI(title="System Anonimizacji Wideo i Audio (Mock API v0.3)", lifespan=lifespan)
register_error_handlers(app)
add_security_headers(app)

# Wszystko poza /auth/login i zasobami GUI wymaga sesji Bearer (CONTRACTS v0.3 pkt d).
protected = APIRouter(dependencies=[Depends(require_session)])


@app.post("/auth/login", response_model=SessionResponse)
def login(payload: LoginRequest) -> SessionResponse:
    try:
        session = security.authenticate(payload.login, payload.password, payload.totp_code)
    except security.AuthenticationError:
        # Jeden komunikat dla każdej przyczyny; blokadę konta liczy security.
        raise api_error(
            401, "invalid_credentials", "Nieprawidłowe dane logowania."
        ) from None
    role: Literal["editor", "authorized"] = (
        "authorized" if session.role == "authorized" else "editor"
    )
    return SessionResponse(token=session.token, user=session.login, role=role)


@protected.post("/auth/logout")
def logout(request: Request) -> dict[str, bool]:
    token = bearer_token(request)
    if token is not None:  # require_session już sprawdziło, że sesja istnieje
        security.logout(token)
    return {"logged_out": True}


@protected.post("/jobs")
async def create_job(request: Request) -> dict[str, str]:
    content_type = request.headers.get("content-type", "")
    filename = "reportaz_01.mp4"

    if "multipart/form-data" in content_type:
        form = await request.form()
        uploaded_file = form.get("file")
        if isinstance(uploaded_file, UploadFile) and uploaded_file.filename:
            filename = uploaded_file.filename
            ext = Path(filename).suffix.lower()
            if ext not in ALLOWED_EXTENSIONS:
                raise api_error(
                    422,
                    "UNSUPPORTED_FORMAT",
                    f"Nieobsługiwany format pliku ({ext or 'brak'}). "
                    "Dozwolone: MP4, MOV, MKV, WEBM, WAV, MP3.",
                )
        config_raw = form.get("config")
        config_dict = json.loads(config_raw) if isinstance(config_raw, str) and config_raw else {}
        config = JobConfig(**config_dict)
    else:
        body = await request.json()
        filename = body.get("filename", filename)
        ext = Path(filename).suffix.lower()
        if ext and ext not in ALLOWED_EXTENSIONS:
            raise api_error(
                422,
                "UNSUPPORTED_FORMAT",
                f"Nieobsługiwany format pliku ({ext}). Dozwolone: MP4, MOV, MKV, WEBM, WAV, MP3.",
            )
        config_dict = body.get("config", body)
        config = JobConfig(**config_dict)

    job_id = "job_001"
    STATE["jobs"][job_id] = {
        "status": "queued",
        "progress": 0,
        "poll_step": 0,
        "filename": filename,
        "config": config.model_dump(),
        "detections": copy.deepcopy(MOCK_DETECTIONS["job_001"]),
    }
    return {"job_id": job_id}


def _job_or_404(job_id: str) -> dict[str, Any]:
    job: dict[str, Any] | None = STATE["jobs"].get(job_id)
    if not job:
        raise api_error(404, "NOT_FOUND", "Nie znaleziono zadania.")
    return job


@protected.get("/jobs/{job_id}", response_model=JobStatusResponse)
def get_job(job_id: str) -> JobStatusResponse:
    job = _job_or_404(job_id)

    # Symulacja kolejki i postępu przetwarzania na danych mockowych
    steps = [
        ("queued", 10),
        ("running", 40),
        ("running", 75),
        ("review", 100),
    ]
    step_idx = job.get("poll_step", 4)
    if step_idx < len(steps):
        status, progress = steps[step_idx]
        job["status"] = status
        job["progress"] = progress
        job["poll_step"] = step_idx + 1

    return JobStatusResponse(job_id=job_id, status=job["status"], progress=job["progress"])


@protected.get("/jobs/{job_id}/detections", response_model=list[Detection])
def get_detections(job_id: str) -> list[Detection]:
    detections: list[Detection] = _job_or_404(job_id)["detections"]
    return detections


@protected.patch("/jobs/{job_id}/detections/{det_id}", response_model=Detection)
def patch_detection(job_id: str, det_id: str, payload: DetectionUpdate) -> Detection:
    job = _job_or_404(job_id)
    for det in job["detections"]:
        if det.id == det_id:
            if payload.status is not None:
                det.status = payload.status
            if payload.bbox is not None:
                det.bbox = payload.bbox
            return det
    raise api_error(404, "DET_NOT_FOUND", "Nie znaleziono wykrycia.")


@protected.post("/jobs/{job_id}/detections", response_model=Detection)
def add_manual_detection(job_id: str, payload: DetectionCreate) -> Detection:
    job = _job_or_404(job_id)
    new_id = f"det_{len(job['detections']) + 1:04d}"
    new_det = Detection(
        id=new_id,
        type=payload.type,
        start_ms=payload.start_ms,
        end_ms=payload.end_ms,
        bbox=payload.bbox,
        confidence=1.0,
        label=payload.label,
        status="manual",
    )
    job["detections"].append(new_det)
    return new_det


@protected.post("/jobs/{job_id}/approve")
def approve_job(job_id: str) -> dict[str, str]:
    job = _job_or_404(job_id)
    job["status"] = "published"
    return {
        "job_id": job_id,
        "status": "published",
        "message_pl": "Materiał zatwierdzony i opublikowany.",
    }


@protected.post("/jobs/{job_id}/restore")
def restore_original(
    job_id: str, payload: RestoreRequest, session: CurrentSession
) -> dict[str, Any]:
    """Odzyskanie oryginału: sesja → zadanie → ``security.authorize_restore`` → ``core``."""
    # Id niezgodne z formatem v0.3 (np. mockowe `job_001`) nie może trafić do audytu,
    # więc jest traktowane jak nieistniejące zadanie.
    if not JOB_ID_RE.match(job_id):
        raise api_error(404, "NOT_FOUND", "Nie znaleziono zadania.")
    _job_or_404(job_id)

    try:
        security.authorize_restore(session, job_id, payload.totp_code)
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

    restore = getattr(core, "restore_original", None)
    if restore is None:
        security.audit("restore_unavailable", session.login, job_id, {"reason": "no_core_restore"})
        raise api_error(
            501,
            "restore_unavailable",
            "Odzyskiwanie oryginału nie jest jeszcze dostępne. Autoryzacja została zapisana.",
        )
    restore(job_id)  # wyjątek => 500 z handlera; `restored: true` tylko po udanym wywołaniu
    return {
        "job_id": job_id,
        "restored": True,
        "message_pl": "Oryginał został odzyskany. Operacja jest zapisana w dzienniku audytu.",
    }


@protected.get("/jobs/{job_id}/report", response_model=FileReport)
def get_job_report(job_id: str) -> FileReport:
    job = STATE["jobs"].get(job_id)
    report = MOCK_REPORT.model_copy()
    if job and job.get("filename"):
        report.file = job["filename"]
    return report


@protected.get("/reports/global")
def get_global_report(format: str | None = Query(default="json")) -> Any:
    if format == "csv":
        csv_content = (
            "file,faces,plates,text,speech,anonymized_total\n"
            f"{MOCK_REPORT.file},{MOCK_REPORT.faces},{MOCK_REPORT.plates},"
            f"{MOCK_REPORT.text},{MOCK_REPORT.speech},{MOCK_REPORT.anonymized_total}\n"
        )
        return PlainTextResponse(content=csv_content, media_type="text/csv")
    return {"jobs_total": 1, "items": [MOCK_REPORT.model_dump()]}


@protected.post("/streams")
def start_stream(payload: StreamStartRequest) -> dict[str, str]:
    stream_id = "stream_001"
    STATE["streams"][stream_id] = MOCK_STREAM_STATUS.model_copy()
    return {"stream_id": stream_id}


@protected.get("/streams/{stream_id}", response_model=StreamStatusResponse)
def get_stream_status(stream_id: str) -> Any:
    stream = STATE["streams"].get(stream_id)
    if not stream:
        raise api_error(404, "NOT_FOUND", "Nie znaleziono transmisji.")
    return stream


@protected.get("/streams/{stream_id}/detections", response_model=list[Detection])
def get_stream_detections(stream_id: str, since_ms: int = Query(default=0)) -> list[Detection]:
    return [d for d in MOCK_DETECTIONS["job_001"] if d.start_ms >= since_ms]


@protected.post("/streams/{stream_id}/stop")
def stop_stream(stream_id: str) -> dict[str, str]:
    stream = STATE["streams"].get(stream_id)
    if not stream:
        raise api_error(404, "NOT_FOUND", "Nie znaleziono transmisji.")
    stream.status = "stopped"
    return {"stream_id": stream_id, "status": "stopped"}


app.include_router(protected)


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
