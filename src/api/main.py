import copy
import json
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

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

app = FastAPI(title="System Anonimizacji Wideo i Audio (Mock API v0.2)")

BASE_DIR = Path(__file__).resolve().parent.parent
GUI_DIR = BASE_DIR / "gui"

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".wav", ".mp3"}
MAX_FILE_SIZE_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB

STATE = {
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


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    msg = "Błąd walidacji danych wejściowych."
    for err in exc.errors():
        loc = ".".join(str(x) for x in err.get("loc", []))
        if "retention_days" in loc:
            msg = "Retencja musi mieścić się w przedziale 5–30 dni."
        elif "scope" in loc:
            msg = "Wybierz co najmniej jeden zakres anonimizacji (Twarz, Tekst lub Audio)."
    return JSONResponse(
        status_code=422,
        content={"code": "VALIDATION_ERROR", "message_pl": msg},
    )


@app.post("/auth/login", response_model=SessionResponse)
def login(payload: LoginRequest):
    if not payload.totp_code or len(payload.totp_code.strip()) != 6:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_2FA", "message_pl": "Brak poprawnego 6-cyfrowego kodu 2FA."},
        )
    if not payload.login or not payload.password:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_CREDENTIALS", "message_pl": "Nieprawidłowy login lub hasło."},
        )
    role = "authorized" if payload.login.lower() in {"admin", "uprawniony", "arkadiusz"} else "editor"
    return SessionResponse(token="mock-jwt-token-v02", user=payload.login, role=role)


@app.post("/jobs")
async def create_job(request: Request):
    content_type = request.headers.get("content-type", "")
    filename = "reportaz_01.mp4"

    if "multipart/form-data" in content_type:
        form = await request.form()
        uploaded_file = form.get("file")
        if uploaded_file and getattr(uploaded_file, "filename", ""):
            filename = uploaded_file.filename
            ext = Path(filename).suffix.lower()
            if ext not in ALLOWED_EXTENSIONS:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "UNSUPPORTED_FORMAT",
                        "message_pl": f"Nieobsługiwany format pliku ({ext or 'brak'}). Dozwolone: MP4, MOV, MKV, WEBM, WAV, MP3.",
                    },
                )
        config_raw = form.get("config")
        config_dict = json.loads(config_raw) if config_raw else {}
        config = JobConfig(**config_dict)
    else:
        body = await request.json()
        filename = body.get("filename", filename)
        ext = Path(filename).suffix.lower()
        if ext and ext not in ALLOWED_EXTENSIONS:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "UNSUPPORTED_FORMAT",
                    "message_pl": f"Nieobsługiwany format pliku ({ext}). Dozwolone: MP4, MOV, MKV, WEBM, WAV, MP3.",
                },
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


@app.get("/jobs/{job_id}", response_model=JobStatusResponse)
def get_job(job_id: str):
    job = STATE["jobs"].get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message_pl": "Nie znaleziono zadania."})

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


@app.get("/jobs/{job_id}/detections", response_model=list[Detection])
def get_detections(job_id: str):
    job = STATE["jobs"].get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message_pl": "Nie znaleziono zadania."})
    return job["detections"]


@app.patch("/jobs/{job_id}/detections/{det_id}", response_model=Detection)
def patch_detection(job_id: str, det_id: str, payload: DetectionUpdate):
    job = STATE["jobs"].get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message_pl": "Nie znaleziono zadania."})
    for det in job["detections"]:
        if det.id == det_id:
            if payload.status is not None:
                det.status = payload.status
            if payload.bbox is not None:
                det.bbox = payload.bbox
            return det
    raise HTTPException(status_code=404, detail={"code": "DET_NOT_FOUND", "message_pl": "Nie znaleziono wykrycia."})


@app.post("/jobs/{job_id}/detections", response_model=Detection)
def add_manual_detection(job_id: str, payload: DetectionCreate):
    job = STATE["jobs"].get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message_pl": "Nie znaleziono zadania."})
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


@app.post("/jobs/{job_id}/approve")
def approve_job(job_id: str):
    job = STATE["jobs"].get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message_pl": "Nie znaleziono zadania."})
    job["status"] = "published"
    return {"job_id": job_id, "status": "published", "message_pl": "Materiał zatwierdzony i opublikowany."}


@app.post("/jobs/{job_id}/restore")
def restore_original(job_id: str, payload: RestoreRequest, request: Request):
    role = request.headers.get("X-User-Role", "editor")
    if role != "authorized":
        raise HTTPException(
            status_code=403,
            detail={"code": "FORBIDDEN", "message_pl": "Brak uprawnień (wymagana rola: authorized)."},
        )
    if not payload.totp_code or len(payload.totp_code.strip()) != 6:
        raise HTTPException(
            status_code=401,
            detail={"code": "INVALID_2FA", "message_pl": "Nieprawidłowy ponowny kod 2FA."},
        )
    return {
        "job_id": job_id,
        "restored": True,
        "message_pl": "Oryginał został odzyskany i zapisany w dzienniku audytu.",
    }


@app.get("/jobs/{job_id}/report", response_model=FileReport)
def get_job_report(job_id: str):
    job = STATE["jobs"].get(job_id)
    report = MOCK_REPORT.model_copy()
    if job and job.get("filename"):
        report.file = job["filename"]
    return report


@app.get("/reports/global")
def get_global_report(format: Optional[str] = Query(default="json")):
    if format == "csv":
        csv_content = (
            "file,faces,plates,text,speech,anonymized_total\n"
            f"{MOCK_REPORT.file},{MOCK_REPORT.faces},{MOCK_REPORT.plates},"
            f"{MOCK_REPORT.text},{MOCK_REPORT.speech},{MOCK_REPORT.anonymized_total}\n"
        )
        return PlainTextResponse(content=csv_content, media_type="text/csv")
    return {"jobs_total": 1, "items": [MOCK_REPORT.model_dump()]}


@app.post("/streams")
def start_stream(payload: StreamStartRequest):
    stream_id = "stream_001"
    STATE["streams"][stream_id] = MOCK_STREAM_STATUS.model_copy()
    return {"stream_id": stream_id}


@app.get("/streams/{stream_id}", response_model=StreamStatusResponse)
def get_stream_status(stream_id: str):
    stream = STATE["streams"].get(stream_id)
    if not stream:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message_pl": "Nie znaleziono transmisji."})
    return stream


@app.get("/streams/{stream_id}/detections", response_model=list[Detection])
def get_stream_detections(stream_id: str, since_ms: int = Query(default=0)):
    return [d for d in MOCK_DETECTIONS["job_001"] if d.start_ms >= since_ms]


@app.post("/streams/{stream_id}/stop")
def stop_stream(stream_id: str):
    stream = STATE["streams"].get(stream_id)
    if not stream:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message_pl": "Nie znaleziono transmisji."})
    stream.status = "stopped"
    return {"stream_id": stream_id, "status": "stopped"}


@app.get("/")
def serve_index():
    return FileResponse(GUI_DIR / "index.html")


app.mount("/static", StaticFiles(directory=str(GUI_DIR)), name="static")