#!/usr/bin/env python3
"""Pomiar detektora tekstu na syntetycznych klatkach (ffmpeg drawtext): czas i pokrycie napisów.

    python scripts/measure_text.py --machine laptop-cpu            # profil z APP_PROFILE (dev)
    python scripts/measure_text.py --machine rtx3060ti --profile gpu

Zapisuje `docs/pomiary/<RRRR-MM-DD>_<maszyna>_tekst_syntetyczny.json` i dopisuje wiersz do
`docs/pomiary/README.md`. To NIE jest pomiar celu FR-05 (95%): napisy są syntetyczne, a prawdą
jest prostokąt narysowanego napisu. Do tego czasu skuteczność na zbiorze testowym jest niezmierzona.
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
sys.path.insert(0, str(ROOT / "scripts"))

import text_clips as tc  # noqa: E402

RESOLUTIONS = ((1280, 720), (1920, 1080), (3840, 2160))
POMIARY = ROOT / "docs" / "pomiary"
COVER_MIN = 0.9  # napis uznany za zakryty, gdy suma ramek pokrywa >= 90% jego prostokąta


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


def measure(profile: str, repeats: int) -> list[dict[str, object]]:
    os.environ["APP_PROFILE"] = profile
    from vision.detectors import build_detectors

    detector = build_detectors(profile)["text"]
    if getattr(detector, "is_stub", False):
        raise SystemExit("Brak modelu tekstu: uruchom scripts/download_models.py.")
    rows: list[dict[str, object]] = []
    for width, height in RESOLUTIONS:
        items = tc.standard_items(height / 720)
        frame = tc.render_frame(width, height, items)
        detector.detect(frame, 0)  # rozgrzewka (ładowanie modelu)
        times = []
        for _ in range(repeats):
            started = time.perf_counter()
            found = detector.detect(frame, 0)
            times.append((time.perf_counter() - started) * 1000)
        boxes = []
        for item in found:
            assert item.bbox is not None
            x, y, w, h = item.bbox
            boxes.append(
                (int(x * width), int(y * height), int((x + w) * width), int((y + h) * height))
            )
        covered = sum(
            tc.coverage(tc.ground_truth(width, height, it), boxes) >= COVER_MIN for it in items
        )
        rows.append(
            {
                "rozdzielczosc": f"{width}x{height}",
                "ms_na_klatke_mediana": round(statistics.median(times), 1),
                "ms_na_klatke_min": round(min(times), 1),
                "napisy_zakryte": covered,
                "napisy_razem": len(items),
                "bloki_wykryte": len(found),
            }
        )
        print(rows[-1])
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--machine", required=True, choices=["laptop-cpu", "rtx3060ti"])
    ap.add_argument("--profile", default="dev", choices=["dev", "gpu"])
    ap.add_argument("--repeats", type=int, default=5)
    a = ap.parse_args()
    rows = measure(a.profile, a.repeats)
    POMIARY.mkdir(parents=True, exist_ok=True)
    today = date.today().isoformat()
    record = {
        "data": today,
        "maszyna": a.machine,
        "profil": a.profile,
        "commit": _commit(),
        "probka": (
            "syntetyczne klatki ffmpeg drawtext, 7 napisow PL/EN 12-110 px (720p), jednolite tlo"
        ),
        "metryka": (
            "ms na klatke (detekcja tekstu, kafelki od text_tiling_min_side) "
            "i pokrycie napisow >= 0,9"
        ),
        "wynik": rows,
        "liczebnosc_proby": (
            f"{len(rows)} rozdzielczosci x {a.repeats} powtorzen; 7 napisow na klatke"
        ),
        "uwagi": "Syntetyk, nie zbior testowy: nie dowodzi celu 95% (FR-05).",
    }
    path = POMIARY / f"{today}_{a.machine}_tekst_syntetyczny.json"
    path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"Zapisano {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
