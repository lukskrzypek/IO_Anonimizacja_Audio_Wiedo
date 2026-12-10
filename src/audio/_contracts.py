"""Typy z CONTRACTS.md (sekcje 1, 2, 8).

Docelowo należą do `core` (osoba A). Jeśli `core.contracts` istnieje, używamy go;
w przeciwnym razie działają poniższe atrapy zgodne z kontraktem v0.2.
"""

from __future__ import annotations

try:  # pragma: no cover - zależy od repo
    from core.contracts import (  # type: ignore[import-not-found]
        Detection,
        JobConfig,
        ValidationError,
    )
except ImportError:  # ATRAPA
    from dataclasses import asdict, dataclass, field

    @dataclass
    class JobConfig:  # ATRAPA (CONTRACTS.md §1)
        scope: list[str] = field(default_factory=lambda: ["face", "txt", "audio"])
        voice_mode: str = "mute"
        reporter_photos: list[str] = field(default_factory=list)
        retention_days: int = 14
        language: str = "pl"

    @dataclass
    class Detection:  # ATRAPA (CONTRACTS.md §2)
        id: str
        type: str
        start_ms: int
        end_ms: int
        bbox: list[float] | None = None
        track_id: int | None = None
        confidence: float = 1.0
        label: str | None = None
        status: str = "auto"

        def to_dict(self) -> dict:
            return asdict(self)

    class ValidationError(Exception):  # ATRAPA (CONTRACTS.md §8)
        def __init__(self, code: str, message_pl: str) -> None:
            super().__init__(message_pl)
            self.code = code
            self.message_pl = message_pl


__all__ = ["Detection", "JobConfig", "ValidationError"]
