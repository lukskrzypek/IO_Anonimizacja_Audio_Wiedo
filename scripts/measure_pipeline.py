#!/usr/bin/env python3
"""Pomiar czasu etapów pipeline na klipie demo (scope face,txt,audio).

    python scripts/make_demo_clip.py                       # raz, tworzy klip 27,8 s
    python scripts/measure_pipeline.py --machine laptop-cpu
    python scripts/measure_pipeline.py --machine rtx3060ti --profile gpu

Zapisuje `docs/pomiary/<RRRR-MM-DD>_<maszyna>_pipeline_demo.json` (wynik jest przebiegiem
zimnym: obejmuje ładowanie modeli). Wiersz do `docs/pomiary/README.md` dopisz ręcznie.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SAMPLE = ROOT / "data" / "samples" / "demo_clip_pl.mp4"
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
    ap.add_argument("--model-dir", default=str(ROOT / "models"))
    a = ap.parse_args()
    if not SAMPLE.is_file():
        raise SystemExit("Brak klipu: uruchom scripts/make_demo_clip.py.")
    os.environ["APP_PROFILE"] = a.profile
    os.environ.setdefault("ANON_AUDIO_MODEL_DIR", a.model_dir)

    from core.bootstrap import register_all
    from core.config import JobConfig
    from core.pipeline import run_pipeline

    modules = register_all()
    with tempfile.TemporaryDirectory() as tmp:
        result = run_pipeline(
            SAMPLE, JobConfig(scope=("face", "txt", "audio")), output_path=Path(tmp) / "out.mp4"
        )
    stages = {key: round(value, 2) for key, value in result.timings.items()}
    by_type: dict[str, int] = {}
    for item in result.detections:
        by_type[item.type] = by_type.get(item.type, 0) + 1
    total = round(sum(result.timings.values()), 2)
    record = {
        "data": date.today().isoformat(),
        "maszyna": a.machine,
        "profil": a.profile,
        "commit": _commit(),
        "probka": (
            "data/samples/demo_clip_pl.mp4 (27,8 s, 720p, TTS pl + 2 napisy), zakres face,txt,audio"
        ),
        "metryka": "sekundy na etap pipeline (perf), przebieg zimny (z ladowaniem modeli)",
        "wynik": {
            "etapy_s": stages,
            "razem_s": total,
            "wspolczynnik_do_czasu_rzeczywistego": round(total / 27.8, 2),
            "detekcje": by_type,
            "ostrzezenia": result.warnings,
            "moduly_prawdziwe": modules,
        },
        "liczebnosc_proby": "1 przebieg, 1 klip",
        "uwagi": (
            "Pojedynczy przebieg zimny, nie mediana. Wynik gpu nalezy zmierzyc na RTX 3060 Ti."
        ),
    }
    POMIARY.mkdir(parents=True, exist_ok=True)
    path = POMIARY / f"{record['data']}_{a.machine}_pipeline_demo.json"
    path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(record["wynik"], ensure_ascii=False, indent=2))
    print(f"Zapisano {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
