#!/usr/bin/env python3
"""Transkrypcja nagrań prowadzącego (Whisper z profilu dev, język en).

    python scripts/transcribe_samples.py

Transkrypt zapisuje wyłącznie do ``data/samples/public/debug/`` (poza repo).
Na stdout tylko liczby słów i zliczenia kategorii PII, bez treści wypowiedzi.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DEBUG = ROOT / "data" / "samples" / "public" / "debug"
SAMPLES = (
    ("video1", ROOT / "data" / "samples" / "video1.mp4"),
    ("video2", ROOT / "data" / "samples" / "video2.mp4"),
)


def transcribe_one(name: str, source: Path) -> dict[str, object]:
    from audio.asr import FasterWhisperTranscriber
    from audio.audio_io import decode_16k_mono
    from audio.pii import find_pii
    from audio.settings import AudioSettings
    from core.media import split_streams
    from core.validation import validate_media

    info = validate_media(source)
    settings = AudioSettings.from_env(profile="dev").resolved()
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="asr-") as raw:
        _video, audio = split_streams(info, Path(raw))
        if audio is None:
            raise SystemExit(f"{source.name}: brak ścieżki dźwiękowej.")
        samples = decode_16k_mono(str(audio))
        transcriber = FasterWhisperTranscriber(settings)
        words = transcriber.transcribe(samples, "en")
    elapsed = time.perf_counter() - started
    spans = find_pii(words, "en")
    counts = Counter(span.label for span in spans)
    DEBUG.mkdir(parents=True, exist_ok=True)
    transcript_path = DEBUG / f"{name}_transcript.json"
    transcript_path.write_text(
        json.dumps(
            {
                "file": source.name,
                "language": "en",
                "model": settings.model,
                "device": transcriber.device,
                "words": [
                    {
                        "text": word.text,
                        "start_ms": word.start_ms,
                        "end_ms": word.end_ms,
                        "prob": word.prob,
                    }
                    for word in words
                ],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    summary = {
        "plik": name,
        "model": settings.model,
        "slow": len(words),
        "pii": dict(counts),
        "pii_razem": len(spans),
        "czas_s": round(elapsed, 2),
        "audio_s": round(info.duration_s, 2),
    }
    print(json.dumps(summary, ensure_ascii=False))
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", default=str(ROOT / "models"))
    parser.add_argument("--only", choices=["video1", "video2"], default=None)
    args = parser.parse_args()
    os.environ.setdefault("APP_PROFILE", "dev")
    os.environ.setdefault("ANON_AUDIO_PROFILE", "dev")
    os.environ.setdefault("ANON_AUDIO_MODEL_DIR", args.model_dir)
    summaries = []
    for name, source in SAMPLES:
        if args.only is not None and name != args.only:
            continue
        if not source.is_file():
            raise SystemExit(f"Brak pliku {source.name}.")
        summaries.append(transcribe_one(name, source))
    out = DEBUG / "asr_summary.json"
    out.write_text(
        json.dumps(summaries, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"Zapisano podsumowanie liczb do {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
