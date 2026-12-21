#!/usr/bin/env python3
"""Przebieg pipeline na nagraniach prowadzącego (profil dev, zakres face,txt,audio, język en).

    python scripts/measure_video_samples.py --machine laptop-cpu

Wyniki wideo i lista detekcji (bez treści mowy) trafiają do ``data/samples/public/debug/``.
Pomiary bez danych osobowych: ``docs/pomiary/<data>_<maszyna>_video1.json`` i ``_video2.json``.
Detektory i progi bez zmian. Gdy ``validate_media`` odrzuci plik, skrypt kończy się błędem
(obejście ffmpeg tylko jako osobny plik, uruchamiane ręcznie).
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from measure_common import emit_actual_profile, install_probes  # noqa: E402

DEBUG = ROOT / "data" / "samples" / "public" / "debug"
POMIARY = ROOT / "docs" / "pomiary"
SAMPLES = (
    ("video1", ROOT / "data" / "samples" / "video1.mp4"),
    ("video2", ROOT / "data" / "samples" / "video2.mp4"),
)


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


def _by_type(detections: tuple[object, ...]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in detections:
        kind = getattr(item, "type", None)
        if isinstance(kind, str):
            counts[kind] = counts.get(kind, 0) + 1
    return counts


def _public_detection(item: object) -> dict[str, object]:
    """Detekcja do arkusza: czasy, typ, ramka. Etykieta kategorii PII zostaje; treść nie."""
    payload = item.to_dict()  # type: ignore[attr-defined]
    return {
        "id": payload["id"],
        "type": payload["type"],
        "start_ms": payload["start_ms"],
        "end_ms": payload["end_ms"],
        "bbox": payload["bbox"],
        "track_id": payload["track_id"],
        "confidence": payload["confidence"],
        "label": payload["label"],
        "status": payload["status"],
    }


def run_one(
    name: str,
    source: Path,
    machine: str,
    profile: str,
    out_dir: Path | None = None,
    output_dir: Path | None = None,
) -> Path:
    from core.bootstrap import register_all
    from core.config import JobConfig
    from core.errors import ValidationError
    from core.pipeline import run_pipeline
    from core.validation import validate_media

    if not source.is_file():
        raise SystemExit(f"Brak pliku {source.name}.")
    try:
        info = validate_media(source)
    except ValidationError as exc:
        raise SystemExit(f"{source.name}: walidacja odrzuciła plik ({exc.code}).") from exc

    debug = output_dir if output_dir is not None else DEBUG
    debug.mkdir(parents=True, exist_ok=True)
    output = debug / f"{name}_anonymized.mp4"
    detections_path = debug / f"{name}_detections.json"
    modules = register_all()
    wall0 = time.perf_counter()
    result = run_pipeline(
        source,
        JobConfig(scope=("face", "txt", "audio"), language="en"),
        output_path=output,
    )
    wall_s = time.perf_counter() - wall0
    stages = {key: round(value, 2) for key, value in result.timings.items()}
    total = round(sum(result.timings.values()), 2)
    by_type = _by_type(result.detections)
    size_bytes = result.output_path.stat().st_size if result.output_path.is_file() else 0
    detections_path.write_text(
        json.dumps(
            [_public_detection(item) for item in result.detections],
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    record = {
        "data": date.today().isoformat(),
        "maszyna": machine,
        "profil": profile,
        "commit": _commit(),
        "probka": (
            f"data/samples/{source.name} ({info.duration_s:.1f} s kontener, "
            f"{info.width}x{info.height}, {info.video_codec}), zakres face,txt,audio, jezyk en"
        ),
        "metryka": "sekundy na etap pipeline (perf), przebieg zimny albo cieply w tej samej sesji",
        "wynik": {
            "etapy_s": stages,
            "razem_s": total,
            "czas_sciany_s": round(wall_s, 2),
            "wspolczynnik_do_czasu_rzeczywistego": round(total / info.duration_s, 2)
            if info.duration_s
            else None,
            "detekcje": by_type,
            "warnings": result.warnings,
            "rozmiar_wyniku_bajty": size_bytes,
            "moduly_prawdziwe": modules,
        },
        "liczebnosc_proby": "1 przebieg, 1 nagranie",
        "uwagi": (
            "Pojedynczy przebieg na laptopie CPU, profil dev, bez zmiany detektorow i progow. "
            "Lista detekcji i plik wynikowy sa poza repo."
        ),
    }
    dest = out_dir if out_dir is not None else POMIARY
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"{record['data']}_{machine}_{name}.json"
    path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    summary = {
        "plik": name,
        "warnings": result.warnings,
        "detekcje": by_type,
        "razem_s": total,
        "rozmiar_wyniku_bajty": size_bytes,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"Zapisano {path}")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--machine", required=True, choices=["laptop-cpu", "rtx3060ti"])
    parser.add_argument("--profile", default="dev", choices=["dev", "gpu"])
    parser.add_argument("--only", choices=["video1", "video2"], default=None)
    parser.add_argument("--model-dir", default=str(ROOT / "models"))
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=None,
        help="Gdzie zapisać wideo wynikowe i listę detekcji (domyślnie data/samples/public/debug).",
    )
    args = parser.parse_args()
    install_probes()
    emit_actual_profile(args.profile)
    os.environ["APP_PROFILE"] = args.profile
    os.environ.setdefault("ANON_AUDIO_MODEL_DIR", args.model_dir)
    for name, source in SAMPLES:
        if args.only is not None and name != args.only:
            continue
        run_one(
            name,
            source,
            args.machine,
            args.profile,
            out_dir=args.out_dir,
            output_dir=args.output_dir,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
