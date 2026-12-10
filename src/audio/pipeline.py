"""Główny przepływ: dekodowanie -> ASR -> wykrywanie danych osobowych -> wyciszanie."""

from __future__ import annotations

import logging
import shutil
import time
from dataclasses import dataclass

from ._contracts import Detection, JobConfig, ValidationError
from .asr import FasterWhisperTranscriber, Transcriber, Word
from .audio_io import decode_16k_mono, probe
from .mute import extract_segments, mute_file
from .pii import find_pii
from .settings import AudioSettings

log = logging.getLogger("anon.audio")
AUDIO_TYPES = ("speech_pii", "voice")
LANGUAGES = ("pl", "en")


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


def _cfg(config, key: str, default=None):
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


def process_audio_timed(
    input_path: str,
    output_path: str,
    config: JobConfig,
    *,
    settings: AudioSettings | None = None,
    transcriber: Transcriber | None = None,
) -> tuple[list[Detection], RunStats]:
    t0 = time.perf_counter()
    settings = (settings or AudioSettings.from_env()).resolved()
    language = _cfg(config, "language", "pl")
    if language not in LANGUAGES:
        raise ValidationError("bad_language", "Język musi być 'pl' albo 'en'.")
    info = probe(input_path)  # ValidationError: format / długość / uszkodzony plik

    if "audio" not in (_cfg(config, "scope", []) or []):
        shutil.copyfile(input_path, output_path)
        return [], RunStats(info.duration_s, time.perf_counter() - t0, 0, 0, 0, "-", "-")
    if _cfg(config, "voice_mode", "mute") == "modify":
        log.warning("voice_mode=modify nie jest obsługiwany przez ten moduł (tylko wyciszenie PII)")

    transcriber = transcriber or FasterWhisperTranscriber(settings)
    t1 = time.perf_counter()
    words = transcriber.transcribe(decode_16k_mono(input_path), language)
    asr_s = time.perf_counter() - t1

    detections = _detections_from_words(
        words, language, settings.margin_ms, round(info.duration_s * 1000)
    )
    t2 = time.perf_counter()
    mute_file(
        input_path,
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
    input_path: str, output_path: str, config: JobConfig, **kwargs
) -> list[Detection]:
    """Kontrakt §3. Dodatkowe argumenty nazwane (`settings`, `transcriber`) są opcjonalne."""
    return process_audio_timed(input_path, output_path, config, **kwargs)[0]


def apply_detections(
    input_path: str,
    output_path: str,
    detections: list[Detection],
    settings: AudioSettings | None = None,
) -> None:
    """Ponowne wyciszenie według (np. po korekcie redaktora) listy detekcji: wszystkie poza
    `rejected`. Czasy bierze dosłownie (margines jest już w detekcji)."""
    settings = (settings or AudioSettings.from_env()).resolved()
    info = probe(input_path)
    ranges = [
        (d.start_ms, d.end_ms)
        for d in detections
        if d.type in AUDIO_TYPES and d.status != "rejected"
    ]
    mute_file(input_path, output_path, info, ranges, settings.fade_ms)


def extract_original_segments(input_path: str, detections: list[Detection]) -> dict[str, bytes]:
    """Kontrakt §3: det_id -> kompletny WAV PCM16 z oryginalnym fragmentem [start_ms, end_ms].
    Odtworzenie: wstaw próbki od `round(start_ms * sr / 1000)` (ten sam przelicznik co przy
    wyciszaniu, `audio_io.ms_to_sample`)."""
    info = probe(input_path)
    ranges = {d.id: (d.start_ms, d.end_ms) for d in detections if d.type in AUDIO_TYPES}
    return extract_segments(input_path, info, ranges)
