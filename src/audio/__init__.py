"""Moduł audio: ASR (faster-whisper) + wykrywanie danych osobowych + wyciszanie."""

from ._contracts import Detection, JobConfig, ValidationError
from .asr import FasterWhisperTranscriber, Transcriber, Word
from .pipeline import (
    RunStats,
    apply_detections,
    extract_original_segments,
    process_audio,
    process_audio_timed,
)
from .settings import AudioConfigError, AudioModelError, AudioSettings

__all__ = [
    "AudioConfigError", "AudioModelError", "AudioSettings", "Detection",
    "FasterWhisperTranscriber", "JobConfig", "RunStats", "Transcriber", "ValidationError",
    "Word", "apply_detections", "extract_original_segments", "process_audio",
    "process_audio_timed",
]  # fmt: skip
