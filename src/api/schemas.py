from typing import Literal

from pydantic import BaseModel, Field, field_validator


class LoginRequest(BaseModel):
    login: str
    password: str
    totp_code: str


class SessionResponse(BaseModel):
    token: str
    user: str
    role: Literal["editor", "authorized"]


class JobConfig(BaseModel):
    scope: list[Literal["face", "txt", "audio"]] = Field(min_length=1)
    voice_mode: Literal["mute", "modify"] = "mute"
    reporter_photos: list[str] | None = None
    retention_days: int = Field(default=14, ge=5, le=30)
    language: Literal["pl", "en"] = "pl"

    @field_validator("scope")
    @classmethod
    def unique_scope(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("Zakres nie może być pusty")
        return list(dict.fromkeys(v))


class Detection(BaseModel):
    id: str
    type: Literal["face", "plate", "text", "speech_pii", "voice"]
    start_ms: int
    end_ms: int
    bbox: list[float] | None = None  # [x, y, w, h] 0-1 lub None dla audio
    track_id: int | None = None
    confidence: float = 1.0
    label: str | None = None
    status: Literal["auto", "approved", "rejected", "manual"] = "auto"


class DetectionCreate(BaseModel):
    type: Literal["face", "plate", "text", "speech_pii", "voice"]
    start_ms: int
    end_ms: int
    bbox: list[float] | None = None
    label: str | None = None


class DetectionUpdate(BaseModel):
    status: Literal["auto", "approved", "rejected", "manual"] | None = None
    bbox: list[float] | None = None


class JobStatusResponse(BaseModel):
    job_id: str
    status: Literal["queued", "running", "review", "published", "rejected", "error"]
    progress: int = Field(ge=0, le=100)


class RestoreRequest(BaseModel):
    totp_code: str


class FileReport(BaseModel):
    file: str
    faces: int
    plates: int
    text: int
    speech: int
    anonymized_total: int


class StreamStartRequest(BaseModel):
    rtsp_in: str
    rtsp_out: str
    config: JobConfig


class StreamStatusResponse(BaseModel):
    status: Literal["starting", "running", "stopped", "error"]
    latency_ms: int
    fps: float
    detections_total: int
    error: str | None = None
