"""Rejestr modułów wideo i audio (CONTRACTS.md sekcje 3 i 4).

Pipeline woła tylko funkcje stąd. Podmiana atrapy nie wymaga zmian w pipeline.
"""

from __future__ import annotations

import logging
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Protocol

from core.config import JobConfig
from core.types import Detection

logger = logging.getLogger(__name__)


class AudioProcessor(Protocol):
    def __call__(self, input_path: str, output_path: str, config: JobConfig) -> list[Detection]: ...


class AudioOriginals(Protocol):
    def __call__(self, input_path: str, detections: list[Detection]) -> dict[str, bytes]: ...


class VideoOriginals(Protocol):
    def __call__(
        self, input_path: str, detections: list[Detection], workdir: Path | None = None
    ) -> Iterator[tuple[str, bytes]]: ...


class VideoRestorer(Protocol):
    def __call__(self, masked_path: str, output_path: str, patch_dir: str) -> int: ...


class VideoProcessor(Protocol):
    def __call__(self, input_path: str, output_path: str, config: JobConfig) -> list[Detection]: ...


class VideoMasker(Protocol):
    def __call__(self, input_path: str, output_path: str, detections: list[Detection]) -> int: ...


class AudioMasker(Protocol):
    def __call__(self, input_path: str, output_path: str, detections: list[Detection]) -> None: ...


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


def _text_stub() -> bool:
    """Domyślna sonda: modelu tekstu nie ma, dopóki vision go nie zgłosi."""
    return False


_text_active: Callable[[], bool] = _text_stub
_audio_originals: AudioOriginals | None = None
_audio_masker: AudioMasker | None = None
_video_originals: VideoOriginals | None = None
_video_restorer: VideoRestorer | None = None
_video_masker: VideoMasker | None = None
_audio: AudioProcessor = stub_process_audio
_video: VideoProcessor = stub_process_video
_plates_active: Callable[[], bool] = _plates_stub


def register_audio(processor: AudioProcessor) -> None:
    """Podpina moduł audio. Domyślnie działa atrapa.

    Zmiana przetwarzania zeruje też wydobywanie oryginalnych fragmentów i masker renderu:
    podpina je osobno ``register_audio_originals`` / ``register_audio_masker`` (po
    ``register_audio``), więc atrapa nigdy nie dziedziczy cudzej.
    """
    global _audio, _audio_originals, _audio_masker
    _audio = processor
    _audio_originals = None
    _audio_masker = None


def register_audio_originals(extractor: AudioOriginals) -> None:
    """Podpina ``extract_original_segments`` (CONTRACTS sekcja 3)."""
    global _audio_originals
    _audio_originals = extractor


def get_audio_originals() -> AudioOriginals | None:
    """Wydobywanie oryginalnych fragmentów audio albo ``None`` (atrapa audio)."""
    return _audio_originals


def register_audio_masker(masker: AudioMasker) -> None:
    """Podpina ponowne wyciszenie wg listy detekcji (CONTRACTS v0.6, render)."""
    global _audio_masker
    _audio_masker = masker


def get_audio_masker() -> AudioMasker | None:
    """Masker audio do renderu albo ``None`` (atrapa audio)."""
    return _audio_masker


def register_video(processor: VideoProcessor) -> None:
    """Podpina moduł wideo. Domyślnie działa atrapa (zeruje też wycinki oryginału i masker)."""
    global _video, _video_originals, _video_restorer, _video_masker
    _video = processor
    _video_originals = None
    _video_restorer = None
    _video_masker = None


def register_video_originals(extractor: VideoOriginals, restorer: VideoRestorer) -> None:
    """Podpina wycinki oryginału i ich nakładanie (CONTRACTS v0.5, sekcja 4)."""
    global _video_originals, _video_restorer
    _video_originals = extractor
    _video_restorer = restorer


def get_video_originals() -> tuple[VideoOriginals, VideoRestorer] | None:
    """Wycinki oryginału wideo i ich nakładanie albo ``None`` (atrapa wideo)."""
    if _video_originals is None or _video_restorer is None:
        return None
    return _video_originals, _video_restorer


def register_video_masker(masker: VideoMasker) -> None:
    """Podpina ponowne nakładanie masek wg listy detekcji (CONTRACTS v0.6, render)."""
    global _video_masker
    _video_masker = masker


def get_video_masker() -> VideoMasker | None:
    """Masker wideo do renderu albo ``None`` (atrapa wideo)."""
    return _video_masker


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


def set_text_active(probe: Callable[[], bool]) -> None:
    """Podpina sprawdzenie modelu tekstu (prawda tylko, gdy model da się załadować)."""
    global _text_active
    _text_active = probe


def text_active() -> bool:
    """Prawda, gdy detektor tekstu ma model. Błąd sondy = atrapa."""
    try:
        return bool(_text_active())
    except Exception:
        logger.warning("Nie udało się sprawdzić modelu tekstu: traktuję detektor jako atrapę.")
        return False


def plates_active() -> bool:
    """Prawda, gdy zarejestrowany detektor tablic ma wagi. Błąd sondy = atrapa."""
    try:
        return bool(_plates_active())
    except Exception:
        logger.warning("Nie udało się sprawdzić wag tablic: traktuję detektor jako atrapę.")
        return False
