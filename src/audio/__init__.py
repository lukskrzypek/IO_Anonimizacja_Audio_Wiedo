"""Moduł audio: ASR (faster-whisper) + wykrywanie danych osobowych + wyciszanie."""

from core.config import JobConfig
from core.errors import ValidationError
from core.types import Detection

from .asr import FasterWhisperTranscriber, Transcriber, Word
from .pipeline import (
    RunStats,
    apply_detections,
    extract_original_segments,
    process_audio,
    process_audio_timed,
    register,
)
from .settings import AudioConfigError, AudioModelError, AudioSettings

__all__ = [
    "AudioConfigError",
    "AudioModelError",
    "AudioSettings",
    "Detection",
    "FasterWhisperTranscriber",
    "JobConfig",
    "RunStats",
    "Transcriber",
    "ValidationError",
    "Word",
    "apply_detections",
    "extract_original_segments",
    "process_audio",
    "process_audio_timed",
    "register",
]
