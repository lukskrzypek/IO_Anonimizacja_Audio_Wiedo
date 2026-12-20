"""Modele żądań i odpowiedzi API (kształt zgodny z CONTRACTS v0.3).

``JobConfig`` i ``Detection`` należą do ``core`` (``core.config.JobConfig``,
``core.types.Detection``); tu są tylko modele HTTP. Konfigurację zadania parsuje
``core.config.JobConfig.from_dict``.
"""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

DetectionType = Literal["face", "plate", "text", "speech_pii", "voice"]
DetectionStatus = Literal["auto", "approved", "rejected", "manual"]
ALLOWED_LABELS = frozenset({"name", "phone", "email", "pesel", "address", "plate"})

BBOX_ERROR = "bbox_invalid"
LABEL_ERROR = "label_invalid"
TIME_ERROR = "time_order"


def _check_bbox(value: list[float] | None) -> list[float] | None:
    """Cztery liczby skończone w 0-1, szerokość i wysokość dodatnie."""
    if value is None:
        return None
    if len(value) != 4 or any(not math.isfinite(v) or not 0.0 <= v <= 1.0 for v in value):
        raise ValueError(BBOX_ERROR)
    if value[2] <= 0 or value[3] <= 0:
        raise ValueError(BBOX_ERROR)
    return value


class LoginRequest(BaseModel):
    login: str
    password: str
    totp_code: str


class SessionResponse(BaseModel):
    token: str
    user: str
    role: Literal["editor", "authorized"]


class Detection(BaseModel):
    id: str
    type: DetectionType
    start_ms: int
    end_ms: int
    bbox: list[float] | None = None  # [x, y, w, h] 0-1 lub None dla audio
    track_id: int | None = None
    confidence: float = 1.0
    label: str | None = None
    status: DetectionStatus = "auto"


class DetectionCreate(BaseModel):
    type: DetectionType
    start_ms: int = Field(ge=0)
    end_ms: int = Field(ge=0)
    bbox: list[float] | None = None
    label: str | None = None

    @field_validator("bbox")
    @classmethod
    def _bbox(cls, v: list[float] | None) -> list[float] | None:
        return _check_bbox(v)

    @field_validator("label")
    @classmethod
    def _label(cls, v: str | None) -> str | None:
        if v is not None and v not in ALLOWED_LABELS:
            raise ValueError(LABEL_ERROR)
        return v

    @model_validator(mode="after")
    def _time(self) -> DetectionCreate:
        if self.start_ms > self.end_ms:
            raise ValueError(TIME_ERROR)
        return self


class DetectionUpdate(BaseModel):
    """PATCH zmienia tylko ``status`` i ``bbox``; inne pola są odrzucane."""

    model_config = ConfigDict(extra="forbid")

    status: DetectionStatus | None = None
    bbox: list[float] | None = None

    @field_validator("bbox")
    @classmethod
    def _bbox(cls, v: list[float] | None) -> list[float] | None:
        return _check_bbox(v)


JobStatus = Literal["queued", "running", "review", "published", "rejected", "error"]


class _JobProgress(BaseModel):
    job_id: str
    status: JobStatus
    progress: int = Field(ge=0, le=100)
    warnings: list[str] = Field(default_factory=list)
    preview_stale: bool = False  # v0.4: są zmiany detekcji od ostatniego renderu


class JobSummary(_JobProgress):
    display_name: str
    created_at: float
    updated_at: float
    language: str
    scope: list[str]


class JobStatusResponse(_JobProgress):
    # Propozycja v0.4.1 (do uzgodnienia): komunikat po polsku, tylko dla status=error.
    message_pl: str | None = None


class PreviewLinkResponse(BaseModel):
    url: str
    expires_in: int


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
    config: dict[str, Any]


class StreamStatusResponse(BaseModel):
    status: Literal["starting", "running", "stopped", "error"]
    latency_ms: int
    fps: float
    detections_total: int
    error: str | None = None
