"""Rejestr modułów wideo i audio (CONTRACTS.md sekcje 3 i 4).

Pipeline woła tylko funkcje stąd. Podmiana atrapy nie wymaga zmian w pipeline.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable
from typing import Protocol

from core.config import JobConfig
from core.types import Detection

logger = logging.getLogger(__name__)


class AudioProcessor(Protocol):
    def __call__(self, input_path: str, output_path: str, config: JobConfig) -> list[Detection]: ...


class VideoProcessor(Protocol):
    def __call__(self, input_path: str, output_path: str, config: JobConfig) -> list[Detection]: ...


def stub_process_audio(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
    """Atrapa modułu audio: kopiuje plik i nie zgłasza wykryć."""
    del config
    shutil.copyfile(input_path, output_path)
    return []


def stub_process_video(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
    """Atrapa modułu wideo: kopiuje plik i nie zgłasza wykryć."""
    del config
    shutil.copyfile(input_path, output_path)
    return []


def _plates_stub() -> bool:
    """Domyślna sonda: wag tablic nie ma, dopóki vision ich nie zgłosi."""
    return False


_audio: AudioProcessor = stub_process_audio
_video: VideoProcessor = stub_process_video
_plates_active: Callable[[], bool] = _plates_stub


def register_audio(processor: AudioProcessor) -> None:
    """Podpina moduł audio. Domyślnie działa atrapa."""
    global _audio
    _audio = processor


def register_video(processor: VideoProcessor) -> None:
    """Podpina moduł wideo. Domyślnie działa atrapa."""
    global _video
    _video = processor


def get_audio() -> AudioProcessor:
    return _audio


def get_video() -> VideoProcessor:
    return _video


def is_audio_stub() -> bool:
    """Prawda, gdy nikt nie podmienił atrapy audio."""
    return _audio is stub_process_audio


def is_video_stub() -> bool:
    """Prawda, gdy nikt nie podmienił atrapy wideo."""
    return _video is stub_process_video


def set_plates_active(probe: Callable[[], bool]) -> None:
    """Podpina sprawdzenie wag tablic. Domyślnie atrapa (brak wag).

    ``probe`` woła moduł vision; rdzeń go nie importuje.
    """
    global _plates_active
    _plates_active = probe


def plates_active() -> bool:
    """Prawda, gdy zarejestrowany detektor tablic ma wagi. Błąd sondy = atrapa."""
    try:
        return bool(_plates_active())
    except Exception:
        logger.warning("Nie udało się sprawdzić wag tablic: traktuję detektor jako atrapę.")
        return False
