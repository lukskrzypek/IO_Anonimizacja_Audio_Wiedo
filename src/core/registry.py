"""Rejestr modułów wideo i audio (CONTRACTS.md sekcje 3 i 4).

Pipeline woła tylko funkcje stąd. Podmiana atrapy nie wymaga zmian w pipeline.
"""

from __future__ import annotations

import shutil
from typing import Protocol

from core.config import JobConfig
from core.types import Detection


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


_audio: AudioProcessor = stub_process_audio
_video: VideoProcessor = stub_process_video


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
