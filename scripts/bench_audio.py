#!/usr/bin/env python3
"""Mierzy czas przetwarzania pliku (do raportu wydajności) i wypisuje wynik.

    python scripts/bench_audio.py nagranie.wav --profile dev --lang pl --repeat 3
    python scripts/bench_audio.py nagranie.wav --profile gpu --loop-minutes 30 --out wynik.json
Wypisuje: długość nagrania, czas całkowity/ASR/wyciszania, RTF, urządzenie, liczbę detekcji.
Nie wypisuje transkrypcji ani żadnych treści.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from measure_common import emit_actual_profile, install_probes, loop_audio  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("--profile", default="dev", choices=["dev", "gpu"])
    ap.add_argument("--model")
    ap.add_argument("--model-dir", default=None)
    ap.add_argument("--lang", default="pl", choices=["pl", "en"])
    ap.add_argument("--repeat", type=int, default=2, help="1. przebieg obejmuje ładowanie modelu")
    ap.add_argument(
        "--loop-minutes",
        type=float,
        default=None,
        help="Zapętla wejście ffmpeg do podanej długości (min), np. 30.",
    )
    ap.add_argument("--out", type=Path, default=None, help="Zapis JSON z czasami (bez treści).")
    a = ap.parse_args(argv)
    install_probes()
    emit_actual_profile(a.profile)

    from audio import AudioSettings, JobConfig, process_audio_timed
    from audio.settings import default_model_dir

    model_dir = a.model_dir or os.environ.get("ANON_AUDIO_MODEL_DIR") or default_model_dir()
    settings = AudioSettings(profile=a.profile, model=a.model, model_dir=model_dir)
    cfg = JobConfig(scope=["audio"], language=a.lang)
    source = Path(a.input)
    if not source.is_file():
        print(f"Brak pliku {source.name}.", file=sys.stderr)
        return 1
    runs: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory() as tmp:
        media = source
        if a.loop_minutes is not None:
            if a.loop_minutes <= 0:
                print("--loop-minutes musi być dodatnie.", file=sys.stderr)
                return 1
            media = loop_audio(source, a.loop_minutes, Path(tmp))
        elif source.suffix.lower() not in {".wav", ".mp3"}:
            ffmpeg = shutil.which("ffmpeg")
            if ffmpeg is None:
                print("Nie znaleziono ffmpeg na PATH.", file=sys.stderr)
                return 1
            extracted = Path(tmp) / f"{source.stem}.wav"
            done = subprocess.run(
                [
                    ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(source), "-vn", "-ac", "1", "-ar", "16000", str(extracted),
                ],
                capture_output=True, check=False, timeout=600, text=True,
            )  # fmt: skip
            if done.returncode != 0 or not extracted.is_file():
                print("Nie udało się wyodrębnić audio z kontenera wideo.", file=sys.stderr)
                return 1
            media = extracted
        suffix = media.suffix
        for run in range(1, a.repeat + 1):
            _, stats = process_audio_timed(
                str(media), str(Path(tmp) / f"out{suffix}"), cfg, settings=settings
            )
            print(f"run {run}: {stats.line()}")
            runs.append(
                {
                    "run": run,
                    "audio_s": round(stats.audio_s, 2),
                    "total_s": round(stats.total_s, 2),
                    "asr_s": round(stats.asr_s, 2),
                    "mute_s": round(stats.mute_s, 2),
                    "rtf": round(stats.rtf, 3),
                    "detections": stats.detections,
                    "model": stats.model,
                    "device": stats.device,
                }
            )
    if a.out is not None:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "profile": a.profile,
            "loop_minutes": a.loop_minutes,
            "runs": runs,
        }
        a.out.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        print(f"Zapisano {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
