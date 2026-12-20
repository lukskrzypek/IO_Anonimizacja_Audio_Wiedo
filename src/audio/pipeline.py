"""Główny przepływ: dekodowanie -> ASR -> wykrywanie danych osobowych -> wyciszanie."""

from __future__ import annotations

import logging
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.config import JobConfig
from core.errors import ValidationError
from core.registry import register_audio, register_audio_masker, register_audio_originals
from core.types import Detection

from .asr import FasterWhisperTranscriber, Transcriber, Word
from .audio_io import (
    AudioInfo,
    atomic_output,
    copy_atomic,
    decode_16k_mono,
    open_as_wav,
    reject_same_path,
    wav_to_mp3,
)
from .mute import extract_segments, mute_file
from .pii import find_pii
from .settings import AudioSettings

log = logging.getLogger("anon.audio")
AUDIO_TYPES = ("speech_pii", "voice")
LANGUAGES = ("pl", "en")
_VOICE_UNAVAILABLE = (
    "Zmiana głosu nie jest jeszcze dostępna (planowana w tygodniu 5). Użyj trybu wyciszenia."
)


@dataclass(frozen=True)
class RunStats:
    audio_s: float
    total_s: float
    asr_s: float
    mute_s: float
    detections: int
    model: str
    device: str

    @property
    def rtf(self) -> float:
        """Real-time factor: czas przetwarzania / długość nagrania (<1 = szybciej niż real-time)."""
        return self.total_s / self.audio_s if self.audio_s else 0.0

    def line(self) -> str:
        return (
            f"audio={self.audio_s:.1f}s total={self.total_s:.2f}s asr={self.asr_s:.2f}s "
            f"mute={self.mute_s:.2f}s rtf={self.rtf:.3f} detections={self.detections} "
            f"model={self.model} device={self.device}"
        )


def _cfg(config: JobConfig | dict[str, Any], key: str, default: Any = None) -> Any:
    if isinstance(config, dict):
        return config.get(key, default)
    return getattr(config, key, default)


def _detections_from_words(
    words: list[Word], language: str, margin_ms: int, duration_ms: int
) -> list[Detection]:
    out: list[Detection] = []
    for n, span in enumerate(find_pii(words, language), start=1):
        ws = words[span.first : span.last + 1]
        prob = sum(w.prob for w in ws) / len(ws)
        out.append(
            Detection(
                id=f"det_a{n:04d}",  # prefiks 'a': brak kolizji z id z wideo (do uzgodnienia z A)
                type="speech_pii",
                start_ms=max(0, ws[0].start_ms - margin_ms),
                end_ms=min(duration_ms, ws[-1].end_ms + margin_ms),
                bbox=None,
                track_id=None,
                confidence=round(max(0.05, min(1.0, span.conf * prob)), 3),
                label=span.label,
                status="auto",
            )
        )
    return out


def _wav_view(info: AudioInfo) -> AudioInfo:
    return AudioInfo("wav", info.sample_rate, info.channels, info.duration_s, None)


def _store(
    input_path: str,
    wav_path: str,
    output_path: str,
    info: AudioInfo,
    ranges: list[tuple[int, int]],
    fade_ms: int,
) -> None:
    """Zapis wyniku. Bez zakresów: kopia oryginału. Inaczej: wyciszenie i ewentualnie MP3."""
    if not ranges:
        copy_atomic(input_path, output_path)
        return
    wav_info = _wav_view(info)
    if info.fmt == "wav":
        with atomic_output(output_path) as tmp:
            mute_file(wav_path, tmp, wav_info, ranges, fade_ms)
        return
    with tempfile.TemporaryDirectory(prefix="anon-audio-") as folder:
        muted = Path(folder) / "muted.wav"
        mute_file(wav_path, str(muted), wav_info, ranges, fade_ms)
        with atomic_output(output_path) as tmp:
            wav_to_mp3(muted, Path(tmp))


def process_audio_timed(
    input_path: str,
    output_path: str,
    config: JobConfig | dict[str, Any],
    *,
    settings: AudioSettings | None = None,
    transcriber: Transcriber | None = None,
) -> tuple[list[Detection], RunStats]:
    t0 = time.perf_counter()
    settings = (settings or AudioSettings.from_env()).resolved()
    language = _cfg(config, "language", "pl")
    if language not in LANGUAGES:
        raise ValidationError("bad_language", "Język musi być 'pl' albo 'en'.")
    reject_same_path(input_path, output_path)

    with open_as_wav(input_path) as (wav_path, info):
        if "audio" not in (_cfg(config, "scope", []) or []):
            copy_atomic(input_path, output_path)
            stats = RunStats(info.duration_s, time.perf_counter() - t0, 0, 0, 0, "-", "-")
            return [], stats
        if _cfg(config, "voice_mode", "mute") == "modify":
            raise ValidationError("voice_mode_unavailable", _VOICE_UNAVAILABLE)

        transcriber = transcriber or FasterWhisperTranscriber(settings)
        t1 = time.perf_counter()
        words = transcriber.transcribe(decode_16k_mono(wav_path), language)
        asr_s = time.perf_counter() - t1

        detections = _detections_from_words(
            words, language, settings.margin_ms, round(info.duration_s * 1000)
        )
        t2 = time.perf_counter()
        _store(
            input_path,
            wav_path,
            output_path,
            info,
            [(d.start_ms, d.end_ms) for d in detections],
            settings.fade_ms,
        )
        mute_s = time.perf_counter() - t2

    stats = RunStats(
        info.duration_s,
        time.perf_counter() - t0,
        asr_s,
        mute_s,
        len(detections),
        str(getattr(getattr(transcriber, "settings", None), "model", "custom")),
        str(getattr(transcriber, "device", "n/a")),
    )
    log.info("audio processed: %s", stats.line())  # tylko liczby, bez treści nagrania
    return detections, stats


def process_audio(
    input_path: str,
    output_path: str,
    config: JobConfig | dict[str, Any],
    **kwargs: Any,
) -> list[Detection]:
    """Kontrakt §3. Dodatkowe argumenty nazwane (`settings`, `transcriber`) są opcjonalne."""
    settings = kwargs.pop("settings", None)
    transcriber = kwargs.pop("transcriber", None)
    if kwargs:
        unexpected = ", ".join(sorted(str(name) for name in kwargs))
        raise TypeError(f"unexpected keyword argument: {unexpected}")
    return process_audio_timed(
        input_path,
        output_path,
        config,
        settings=settings,
        transcriber=transcriber,
    )[0]


def apply_detections(
    input_path: str,
    output_path: str,
    detections: list[Detection],
    settings: AudioSettings | None = None,
) -> None:
    """Ponowne wyciszenie według (np. po korekcie redaktora) listy detekcji: wszystkie poza
    `rejected`. Czasy bierze dosłownie (margines jest już w detekcji)."""
    settings = (settings or AudioSettings.from_env()).resolved()
    reject_same_path(input_path, output_path)
    with open_as_wav(input_path) as (wav_path, info):
        ranges = [
            (d.start_ms, d.end_ms)
            for d in detections
            if d.type in AUDIO_TYPES and d.status != "rejected"
        ]
        _store(input_path, wav_path, output_path, info, ranges, settings.fade_ms)


def extract_original_segments(input_path: str, detections: list[Detection]) -> dict[str, bytes]:
    """Kontrakt §3: det_id -> kompletny WAV PCM16 z oryginalnym fragmentem [start_ms, end_ms].
    Odtworzenie: wstaw próbki od `round(start_ms * sr / 1000)` (ten sam przelicznik co przy
    wyciszaniu, `audio_io.ms_to_sample`)."""
    with open_as_wav(input_path) as (wav_path, info):
        ranges = {d.id: (d.start_ms, d.end_ms) for d in detections if d.type in AUDIO_TYPES}
        return extract_segments(wav_path, _wav_view(info), ranges)


def register() -> None:
    """Podpina ``process_audio`` pod rejestr pipeline (zamiast atrapy).

    Nie jest wołane przy imporcie. Przy starcie aplikacji zrobi to ``core.bootstrap`` (P5).
    """
    register_audio(process_audio)
    register_audio_originals(extract_original_segments)
    register_audio_masker(apply_detections)


# Re-eksport używany przez testy historyczne (`probe` przy sprawdzaniu MP3).
__all__ = [
    "RunStats",
    "apply_detections",
    "extract_original_segments",
    "process_audio",
    "process_audio_timed",
    "register",
]
