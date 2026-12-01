"""Wspólny format detekcji wideo i audio (CONTRACTS.md sekcja 2)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from core.errors import ValidationError

VALID_DETECTION_TYPES = frozenset({"face", "plate", "text", "speech_pii", "voice"})
VALID_DETECTION_STATUSES = frozenset({"auto", "approved", "rejected", "manual"})

_OBJECT = "Detekcja musi być obiektem."
_ID = "Identyfikator detekcji musi być niepustym tekstem."
_TYPE = "Typ detekcji musi być jednym z: face, plate, text, speech_pii, voice."
_TIME = "Czas detekcji musi być nieujemną liczbą całkowitą milisekund."
_RANGE = "Koniec detekcji nie może być wcześniejszy niż początek."
_BBOX = "Ramka musi mieć cztery liczby od 0 do 1 albo być pusta."
_TRACK = "Identyfikator śladu musi być liczbą całkowitą albo pusty."
_CONFIDENCE = "Pewność detekcji musi być liczbą."
_LABEL = "Etykieta detekcji musi być tekstem albo pusta."
_STATUS = "Status detekcji musi być jednym z: auto, approved, rejected, manual."


def _require(data: dict[str, Any], key: str) -> Any:
    if key not in data:
        raise ValidationError("detection_invalid", f"Detekcja nie ma pola {key}.")
    return data[key]


def _as_int(value: Any, message: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError("detection_invalid", message)
    return value


def _bbox(value: Any) -> tuple[float, float, float, float] | None:
    if value is None:
        return None
    if isinstance(value, str) or not isinstance(value, (list, tuple)) or len(value) != 4:
        raise ValidationError("detection_invalid", _BBOX)
    numbers: list[float] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValidationError("detection_invalid", _BBOX)
        parsed = float(item)
        if not math.isfinite(parsed) or not 0.0 <= parsed <= 1.0:
            raise ValidationError("detection_invalid", _BBOX)
        numbers.append(parsed)
    return (numbers[0], numbers[1], numbers[2], numbers[3])


@dataclass(frozen=True)
class Detection:
    """Jedno wykrycie albo ręczna maska. Czas liczony od początku materiału."""

    id: str
    type: str
    start_ms: int
    end_ms: int
    bbox: tuple[float, float, float, float] | None
    track_id: int | None
    confidence: float
    label: str | None
    status: str

    def __post_init__(self) -> None:
        if not isinstance(self.id, str) or not self.id.strip():
            raise ValidationError("detection_invalid", _ID)
        if self.type not in VALID_DETECTION_TYPES:
            raise ValidationError("detection_invalid", _TYPE)
        start = _as_int(self.start_ms, _TIME)
        end = _as_int(self.end_ms, _TIME)
        if start < 0 or end < 0:
            raise ValidationError("detection_invalid", _TIME)
        if end < start:
            raise ValidationError("detection_invalid", _RANGE)
        if self.bbox is not None and (not isinstance(self.bbox, tuple) or len(self.bbox) != 4):
            raise ValidationError("detection_invalid", _BBOX)
        if self.bbox is not None:
            _bbox(self.bbox)
        if self.track_id is not None and (
            isinstance(self.track_id, bool) or not isinstance(self.track_id, int)
        ):
            raise ValidationError("detection_invalid", _TRACK)
        confidence = self.confidence
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not math.isfinite(float(confidence))
        ):
            raise ValidationError("detection_invalid", _CONFIDENCE)
        if self.label is not None and not isinstance(self.label, str):
            raise ValidationError("detection_invalid", _LABEL)
        if self.status not in VALID_DETECTION_STATUSES:
            raise ValidationError("detection_invalid", _STATUS)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "bbox": None if self.bbox is None else list(self.bbox),
            "track_id": self.track_id,
            "confidence": self.confidence,
            "label": self.label,
            "status": self.status,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Detection:
        if not isinstance(data, dict):
            raise ValidationError("detection_invalid", _OBJECT)
        confidence = _require(data, "confidence")
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)):
            raise ValidationError("detection_invalid", _CONFIDENCE)
        track = _require(data, "track_id")
        if track is not None:
            track = _as_int(track, _TRACK)
        label = _require(data, "label")
        if label is not None and not isinstance(label, str):
            raise ValidationError("detection_invalid", _LABEL)
        return cls(
            id=_require(data, "id"),
            type=_require(data, "type"),
            start_ms=_require(data, "start_ms"),
            end_ms=_require(data, "end_ms"),
            bbox=_bbox(_require(data, "bbox")),
            track_id=track,
            confidence=float(confidence),
            label=label,
            status=_require(data, "status"),
        )
