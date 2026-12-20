#!/usr/bin/env python3
"""Pomiar czasu detekcji tablic na klatkę (A3.4): 720p / 1080p / 4K (kafelki od progu z profilu).

    python scripts/measure_plates.py --machine laptop-cpu
    python scripts/measure_plates.py --machine rtx3060ti --profile gpu

Klatka pochodzi z `data/samples/video1.mp4` (czy są na niej tablice, nie sprawdzano), więc to
pomiar czasu, NIE skuteczności. Skuteczność (FR-04) mierzymy osobno na PP4AV na maszynie RTX. Wynik:
`docs/pomiary/<RRRR-MM-DD>_<maszyna>_tablice_czas.json`; wiersz do README dopisz ręcznie.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SAMPLE = ROOT / "data" / "samples" / "video1.mp4"
RESOLUTIONS = ((1280, 720), (1920, 1080), (3840, 2160))
POMIARY = ROOT / "docs" / "pomiary"


def _commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            cwd=ROOT,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return out.stdout.strip() or "nieznany"
    except OSError:
        return "nieznany"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--machine", required=True, choices=["laptop-cpu", "rtx3060ti"])
    ap.add_argument("--profile", default="dev", choices=["dev", "gpu"])
    ap.add_argument("--repeats", type=int, default=5)
    a = ap.parse_args()
    os.environ["APP_PROFILE"] = a.profile

    import cv2

    from vision.detectors import build_detectors
    from vision.settings import load_vision_settings

    detector = build_detectors(a.profile)["plate"]
    if getattr(detector, "is_stub", False):
        raise SystemExit("Brak wag tablic lub pakietu: scripts/download_models.py, extra `plates`.")
    capture = cv2.VideoCapture(str(SAMPLE))
    capture.set(cv2.CAP_PROP_POS_MSEC, 2000)
    ok, base = capture.read()
    capture.release()
    if not ok:
        raise SystemExit(f"Nie można odczytać klatki z {SAMPLE}.")
    rows: list[dict[str, object]] = []
    for width, height in RESOLUTIONS:
        frame = cv2.resize(base, (width, height))
        detector.detect(frame, 0)  # rozgrzewka (ładowanie modelu)
        times = []
        for _ in range(a.repeats):
            started = time.perf_counter()
            found = detector.detect(frame, 0)
            times.append((time.perf_counter() - started) * 1000)
        rows.append(
            {
                "rozdzielczosc": f"{width}x{height}",
                "ms_na_klatke_mediana": round(statistics.median(times), 1),
                "ms_na_klatke_min": round(min(times), 1),
                "wykrycia_informacyjnie": len(found),
            }
        )
        print(rows[-1])
    settings = load_vision_settings(a.profile)
    record = {
        "data": date.today().isoformat(),
        "maszyna": a.machine,
        "profil": a.profile,
        "commit": _commit(),
        "model": settings.plate_model_path.name,
        "probka": (
            "klatka video1.mp4 przeskalowana do 720p/1080p/4K "
            "(obecnosc tablic w kadrze nie byla sprawdzana)"
        ),
        "metryka": "ms na klatke detekcji tablic (kafelki od plate_tiling_min_side)",
        "wynik": rows,
        "liczebnosc_proby": f"{len(rows)} rozdzielczosci x {a.repeats} powtorzen",
        "uwagi": "tylko czas; skutecznosc FR-04 niezmierzona (PP4AV na RTX)",
    }
    POMIARY.mkdir(parents=True, exist_ok=True)
    out = POMIARY / f"{record['data']}_{a.machine}_tablice_czas.json"
    out.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"Zapisano {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
