#!/usr/bin/env python3
"""Mierzy czas przetwarzania pliku (do raportu wydajności) i wypisuje wynik.

    python scripts/bench_audio.py nagranie.wav --profile dev --lang pl --repeat 3
Wypisuje: długość nagrania, czas całkowity/ASR/wyciszania, RTF, urządzenie, liczbę detekcji.
Nie wypisuje transkrypcji ani żadnych treści.
"""

import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from audio import AudioSettings, JobConfig, process_audio_timed  # noqa: E402
from audio.settings import default_model_dir  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("input")
ap.add_argument("--profile", default="dev", choices=["dev", "gpu"])
ap.add_argument("--model")
ap.add_argument(
    "--model-dir",
    default=os.environ.get("ANON_AUDIO_MODEL_DIR") or default_model_dir(),
)
ap.add_argument("--lang", default="pl", choices=["pl", "en"])
ap.add_argument("--repeat", type=int, default=2, help="1. przebieg obejmuje ładowanie modelu")
a = ap.parse_args()

settings = AudioSettings(profile=a.profile, model=a.model, model_dir=a.model_dir)
cfg = JobConfig(scope=["audio"], language=a.lang)
suffix = Path(a.input).suffix
with tempfile.TemporaryDirectory() as tmp:
    for run in range(1, a.repeat + 1):
        _, stats = process_audio_timed(
            a.input, str(Path(tmp) / f"out{suffix}"), cfg, settings=settings
        )
        print(f"run {run}: {stats.line()}")
