#!/usr/bin/env python3
"""Mierzy czas i RTF `process_audio` na długim nagraniu sklejonym z próbek WAV.

    python scripts/bench_audio_long.py --lang pl --model-dir models            # 30 minut
    python scripts/bench_audio_long.py --lang pl --model-dir models --minutes 1

Próbki (domyślnie data/samples/speech_<lang>.wav) są powtarzane z ciszą, aż do zadanej
długości. Muszą mieć ten sam format PCM. Nagranie i wynik powstają w katalogu tymczasowym,
który jest usuwany. Wypisywane są tylko liczby.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import wave
from itertools import cycle
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from audio import (  # noqa: E402
    AudioSettings,
    FasterWhisperTranscriber,
    Transcriber,
    ValidationError,
    process_audio_timed,
)

_MAX_MINUTES = 30.0
_DEFAULT_SILENCE_S = 1.0


class _InputError(Exception):
    """Błędne wejście; komunikat po polsku, bez ścieżek."""


def _make_transcriber(settings: AudioSettings) -> Transcriber:
    return FasterWhisperTranscriber(settings)


def _read_sample(path: Path) -> tuple[tuple[int, int, int], bytes]:
    """((kanały, bajty na próbkę, częstotliwość), ramki PCM)."""
    if not path.is_file():
        raise _InputError(
            "Brak pliku próbki. Wygeneruj próbki: python scripts/make_speech_samples.py"
        )
    try:
        with wave.open(str(path), "rb") as w:
            params = (w.getnchannels(), w.getsampwidth(), w.getframerate())
            data = w.readframes(w.getnframes())
    except (OSError, EOFError, wave.Error) as exc:
        raise _InputError("Nie można odczytać próbki WAV.") from exc
    if not data:
        raise _InputError("Próbka WAV jest pusta.")
    return params, data


def _build(samples: list[Path], target: Path, seconds: float, silence_s: float) -> None:
    """Skleja próbki z ciszą do pliku o długości dokładnie `seconds`."""
    loaded = [_read_sample(p) for p in samples]
    params = loaded[0][0]
    if any(p != params for p, _ in loaded):
        raise _InputError("Próbki muszą mieć ten sam format.")
    channels, width, rate = params
    frame = channels * width
    # cisza w PCM 8-bit to 128, w pozostałych 0
    gap = (b"\x80" if width == 1 else b"\x00") * (int(silence_s * rate) * frame)
    left = int(seconds * rate) * frame
    with wave.open(str(target), "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        for _, data in cycle(loaded):
            chunk = (data + gap)[:left]
            out.writeframes(chunk)
            left -= len(chunk)
            if left <= 0:
                break


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--lang", choices=["pl", "en"], default="pl")
    ap.add_argument("--minutes", type=float, default=_MAX_MINUTES, help="od 0 do 30")
    ap.add_argument("--input", nargs="+", help="próbki WAV zamiast domyślnej")
    ap.add_argument("--silence-s", type=float, default=_DEFAULT_SILENCE_S)
    ap.add_argument("--model")
    ap.add_argument("--model-dir")
    a = ap.parse_args(argv)
    if not 0 < a.minutes <= _MAX_MINUTES:
        ap.error("--minutes musi być większe od 0 i nie większe niż 30")
    if not 0 <= a.silence_s <= 60:
        ap.error("--silence-s musi być w zakresie 0-60")

    default = ROOT / "data" / "samples" / f"speech_{a.lang}.wav"
    samples = [Path(p) for p in a.input] if a.input else [default]
    settings = AudioSettings(model=a.model, model_dir=a.model_dir)
    try:
        with tempfile.TemporaryDirectory(prefix="anon-bench-") as folder:
            long_wav = Path(folder) / "long.wav"
            _build(samples, long_wav, a.minutes * 60, a.silence_s)
            _, stats = process_audio_timed(
                str(long_wav),
                str(Path(folder) / "out.wav"),
                {"scope": ["audio"], "language": a.lang},
                settings=settings,
                transcriber=_make_transcriber(settings),
            )
    except _InputError as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        return 2
    except ValidationError as exc:
        print(f"Błąd: {exc.message_pl}", file=sys.stderr)
        return 2
    print(stats.line())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
