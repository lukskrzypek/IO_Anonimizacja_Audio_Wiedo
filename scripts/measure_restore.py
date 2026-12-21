#!/usr/bin/env python3
"""Pomiar zapisu oryginałów i odzyskiwania na klipie demo (A3.3): czas, rozmiar blobów, PSNR.

    python scripts/make_demo_clip.py                       # raz
    python scripts/measure_restore.py --machine laptop-cpu
    python scripts/measure_restore.py --machine rtx3060ti --profile gpu

Zapisuje `docs/pomiary/<RRRR-MM-DD>_<maszyna>_odzyskiwanie_demo.json`. Magazyn security jest w
katalogu tymczasowym z hasłem jednorazowym; nic nie trafia do repo. Wiersz do README dopisz ręcznie.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from measure_common import emit_actual_profile, install_probes  # noqa: E402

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


def _frame(path: Path, second: float) -> Any:
    import cv2

    capture = cv2.VideoCapture(str(path))
    capture.set(cv2.CAP_PROP_POS_MSEC, second * 1000)
    ok, image = capture.read()
    capture.release()
    return image if ok else None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--machine", required=True, choices=["laptop-cpu", "rtx3060ti"])
    ap.add_argument("--profile", default="dev", choices=["dev", "gpu"])
    ap.add_argument("--model-dir", default=str(ROOT / "models"))
    ap.add_argument("--input", type=Path, default=None, help="Nagranie zamiast klipu demo.")
    ap.add_argument("--out-dir", type=Path, default=None)
    a = ap.parse_args()
    install_probes()
    emit_actual_profile(a.profile)
    sample = a.input if a.input is not None else SAMPLE
    if not sample.is_file():
        if a.input is None:
            raise SystemExit("Brak klipu: uruchom scripts/make_demo_clip.py.")
        raise SystemExit(f"Brak pliku {sample.name}.")
    os.environ["APP_PROFILE"] = a.profile
    os.environ.setdefault("ANON_AUDIO_MODEL_DIR", a.model_dir)

    import numpy as np
    import pyotp

    import security
    from core import restore_original
    from core.bootstrap import register_all
    from core.config import JobConfig, load_profile
    from core.pipeline import run_pipeline
    from security.db import connect
    from vision.masking import pixel_region
    from vision.settings import load_vision_settings

    register_all()
    job_id = "job_" + "0123456789ab"
    settings = load_vision_settings(a.profile)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        security.configure(root / "sec", "haslo-pomiarowe-jednorazowe")
        secret = security.create_user("pomiar", "haslo-pomiarowe-1", role="authorized")
        from dataclasses import replace

        profile = replace(load_profile(), data_dir=root / "work", output_dir=root / "out")
        result = run_pipeline(
            sample,
            JobConfig(scope=("face", "txt", "audio")),
            profile,
            job_id=job_id,
        )
        with connect() as conn:
            rows = conn.execute("SELECT det_id, blob FROM mappings WHERE job_id=?", (job_id,))
            sizes = {row[0]: len(row[1]) for row in rows.fetchall()}
        video_bytes = sum(v for k, v in sizes.items() if ".p" in k)
        audio_bytes = sum(v for k, v in sizes.items() if k.startswith("det_a"))
        totp = pyotp.TOTP(secret)
        session = security.authenticate("pomiar", "haslo-pomiarowe-1", totp.now())
        time.sleep(31)  # nowy krok TOTP (kod z logowania jest zużyty)
        started = time.perf_counter()
        restored = restore_original(session, job_id, totp.now(), profile)
        restore_s = time.perf_counter() - started

        psnr: list[float] = []
        biggest = sorted(
            (d for d in result.detections if d.bbox is not None and d.type in {"face", "text"}),
            key=lambda d: d.end_ms - d.start_ms,
            reverse=True,
        )[:5]
        for det in biggest:
            second = (det.start_ms + det.end_ms) / 2000
            original = _frame(sample, second)
            after = _frame(restored, second)
            if original is None or after is None or det.bbox is None:
                continue
            height, width = original.shape[:2]
            region = pixel_region(det.bbox, width, height, settings.mask_padding)
            if region is None:
                continue
            x0, y0, x1, y1 = region
            diff = original[y0:y1, x0:x1].astype(np.float64) - after[y0:y1, x0:x1]
            mse = float(np.mean(diff**2))
            psnr.append(99.0 if mse == 0 else round(10 * float(np.log10(255.0**2 / mse)), 1))

    wynik = {
        "czasy_s": {k: round(v, 2) for k, v in result.timings.items()},
        "odzyskiwanie_s": round(restore_s, 2),
        "bloby": {
            "kawalki_obrazu": sum(1 for k in sizes if ".p" in k),
            "segmenty_audio": sum(1 for k in sizes if k.startswith("det_a")),
            "obraz_MB": round(video_bytes / 1e6, 2),
            "audio_MB": round(audio_bytes / 1e6, 2),
            "najwiekszy_blob_MB": round(max(sizes.values()) / 1e6, 2) if sizes else 0,
        },
        "psnr_db_obszary_masek": psnr,
        "psnr_db_mediana": round(statistics.median(psnr), 1) if psnr else None,
        "ostrzezenia": result.warnings,
    }
    record = {
        "data": date.today().isoformat(),
        "maszyna": a.machine,
        "profil": a.profile,
        "commit": _commit(),
        "probka": (
            f"{sample.name}, zakres face,txt,audio"
            if a.input is not None
            else "data/samples/demo_clip_pl.mp4 (27,8 s, 720p), zakres face,txt,audio"
        ),
        "metryka": "czas zapisu i odzyskania, rozmiar blobow (po szyfrowaniu), PSNR masek",
        "wynik": wynik,
        "liczebnosc_proby": "1 przebieg, 1 klip; PSNR: 5 najdluzszych detekcji",
        "uwagi": "Rozmiary 4K/30 min to ekstrapolacja z tego klipu, nie pomiar.",
    }
    dest = a.out_dir if a.out_dir is not None else POMIARY
    dest.mkdir(parents=True, exist_ok=True)
    stem = "odzyskiwanie" if a.input is not None else "odzyskiwanie_demo"
    path = dest / f"{record['data']}_{a.machine}_{stem}.json"
    path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(wynik, ensure_ascii=False, indent=2))
    print(f"Zapisano {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
