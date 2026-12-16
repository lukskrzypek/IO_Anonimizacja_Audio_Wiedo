"""Transkrypcja mowy z czasami słów (faster-whisper, tylko offline).

Transkrypcja zawiera dane osobowe: NIE jest logowana ani zapisywana. Żyje wyłącznie w pamięci
na czas wykrywania. Model musi być wcześniej pobrany (`scripts/download_models.py`).
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from core.errors import ValidationError

from .settings import AudioModelError, AudioSettings, effective_device

LANGUAGES = ("pl", "en")


def check_language(language: object) -> str:
    """Język z konfiguracji zadania. Brak lub inna wartość to błąd, nigdy autodetekcja."""
    if language is None or language == "":
        raise ValidationError(
            "language_missing", "Brak języka w konfiguracji zadania. Wybierz 'pl' albo 'en'."
        )
    if not isinstance(language, str) or language not in LANGUAGES:
        raise ValidationError("bad_language", "Język musi być 'pl' albo 'en'.")
    return language


@dataclass(frozen=True)
class Word:
    text: str
    start_ms: int
    end_ms: int
    prob: float = 1.0


class Transcriber(Protocol):
    def transcribe(self, audio_16k_mono: np.ndarray, language: str) -> list[Word]: ...


_models: dict[tuple[Any, ...], Any] = {}
_lock = threading.RLock()


class FasterWhisperTranscriber:
    def __init__(self, settings: AudioSettings | None = None) -> None:
        self.settings = (settings or AudioSettings.from_env()).resolved()
        self.device, self.compute_type = effective_device(self.settings)

    def _load(self) -> Any:
        from faster_whisper import WhisperModel

        key = (self.settings.model, self.device, self.compute_type, self.settings.model_dir)
        with _lock:
            if key not in _models:
                try:
                    _models[key] = WhisperModel(
                        self.settings.model,
                        device=self.device,
                        compute_type=self.compute_type,
                        download_root=self.settings.model_dir,
                        local_files_only=True,  # brak sieci w trakcie działania
                    )
                except Exception as exc:  # noqa: BLE001
                    if self.device == "cuda":  # fallback na CPU (np. brak VRAM/sterownika)
                        self.device, self.compute_type = "cpu", "int8"
                        return self._load()
                    raise AudioModelError(
                        f"Brak modelu ASR '{self.settings.model}' na dysku "
                        f"(katalog: {self.settings.model_dir or 'domyślny cache'}). "
                        "Pobierz go wcześniej: python scripts/download_models.py "
                        f"{self.settings.model}"
                    ) from exc
            return _models[key]

    def transcribe(self, audio_16k_mono: np.ndarray, language: str) -> list[Word]:
        check_language(language)
        if audio_16k_mono.size == 0:
            return []
        try:
            return self._run(self._load(), audio_16k_mono, language)
        except RuntimeError:
            if self.device != "cuda":
                raise
            self.device, self.compute_type = "cpu", "int8"  # np. CUDA out of memory
            return self._run(self._load(), audio_16k_mono, language)

    def _run(self, model: Any, audio: np.ndarray, language: str) -> list[Word]:
        segments, _ = model.transcribe(
            audio,
            language=language,
            word_timestamps=True,
            beam_size=self.settings.beam_size,
            vad_filter=self.settings.vad_filter,
            condition_on_previous_text=False,
        )
        words: list[Word] = []
        for seg in segments:  # generator: właściwa praca dzieje się tutaj
            for w in seg.words or []:
                words.append(
                    Word(
                        w.word.strip(),
                        round(w.start * 1000),
                        round(w.end * 1000),
                        float(w.probability),
                    )
                )
        return [w for w in words if w.text]
