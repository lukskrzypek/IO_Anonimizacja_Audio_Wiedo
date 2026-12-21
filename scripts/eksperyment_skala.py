#!/usr/bin/env python3
"""Eksperyment skali wejścia: detekcja na stratyfikowanej próbce obrazów z `index.json`.

Nie zmienia kodu detektorów: konfiguracje to nadpisania `VisionSettings` na czas przebiegu.

    python scripts/eksperyment_skala.py --config baseline --out <plik.jsonl>
    python scripts/eksperyment_skala.py --config kafelki640 --out <plik2.jsonl>

Konfiguracje:
  baseline    ustawienia profilu bez kafelków (`enabled: false`), próg wejściowy 0,05; to samo, co
              mierzono przed wprowadzeniem `face_tiles`/`plate_tiles` (analiza_pp4av.md)
  profil      kafelki dokładnie wg profilu (`gpu`: tablice zawsze, twarze od szerokości 1280 px)
  kafelki640  twarze i tablice zawsze w kafelkach 640x640 z 25% zakładką (obok przebiegu globalnego)

Próbka: do `--per-group` obrazów z oznaczeniami na podfolder (fisheye pominięty), najpierw obrazy
z twarzą (`--face-first`), reszta losowo ze stałym ziarnem. Wynik w formacie `run_detectors.py`.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))
sys.path.insert(0, str(_ROOT / "scripts"))

from measure_common import (  # noqa: E402
    PeakVram,
    emit_actual_profile,
    install_probes,
    make_clip,
    percentile,
)

install_probes()

import run_detectors as rd  # noqa: E402

from core.config import load_profile  # noqa: E402
from vision.detectors import PlateDetector, YuNetFaceDetector  # noqa: E402
from vision.settings import TilesConfig, load_vision_settings  # noqa: E402

DEFAULT_INDEX = _ROOT / "data" / "samples" / "public" / "converted" / "pp4av" / "index.json"


def sample_images(
    index: dict[str, Any], per_group: int, face_first: int, seed: int
) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    by_group: dict[str, list[dict[str, Any]]] = {}
    for item in index["images"]:
        if sum(item["objects"].values()) > 0:
            by_group.setdefault(item["group"], []).append(item)
    chosen: list[dict[str, Any]] = []
    for group in sorted(by_group):
        pool = sorted(by_group[group], key=lambda i: i["id"])
        faces = [i for i in pool if i["objects"].get("face")]
        take = rng.sample(faces, min(face_first, len(faces), per_group))
        rest = [i for i in pool if i not in take]
        take += rng.sample(rest, min(per_group - len(take), len(rest)))
        chosen.extend(take)
    return sorted(chosen, key=lambda i: i["id"])


def build(config: str, profile_name: str, device: str, min_conf: float) -> dict[str, Any]:
    profile = replace(load_profile(profile_name), device=device)
    settings = replace(
        load_vision_settings(profile_name),
        face_score_threshold=min_conf,
        plate_score_threshold=min_conf,
    )
    if config == "kafelki640":
        settings = replace(
            settings,
            face_tiles=TilesConfig(enabled=True, size=640, overlap=0.25),
            plate_tiles=TilesConfig(enabled=True, size=640, overlap=0.25),
        )
    elif config == "baseline":
        # profil gpu ma teraz kafelki włączone; baseline = bez kafelków (jak w analiza_pp4av.md)
        settings = replace(
            settings,
            face_tiles=replace(settings.face_tiles, enabled=False),
            plate_tiles=replace(settings.plate_tiles, enabled=False),
        )
    elif config != "profil":
        raise SystemExit(f"Nieznana konfiguracja: {config}")
    return {
        "face": YuNetFaceDetector(settings, profile, profile_name),
        "plate": PlateDetector(settings, profile, profile_name),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    parser.add_argument(
        "--config", choices=["baseline", "kafelki640", "profil"], default="baseline"
    )
    parser.add_argument("--profile", default="gpu")
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--min-conf", type=float, default=0.05)
    parser.add_argument("--per-group", type=int, default=40)
    parser.add_argument("--face-first", type=int, default=25)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bench-video", type=Path, default=None, help="Wideo do pomiaru N i VRAM.")
    parser.add_argument("--tiles-n", default="1,3,5,10", help="Wartości N po przecinku.")
    parser.add_argument("--heights", default="720,1080,2160", help="Wysokości po przecinku.")
    parser.add_argument("--frames", type=int, default=30, help="Klatek na pomiar --bench-video.")
    parser.add_argument(
        "--bench-configs", default="baseline,profil", help="Konfiguracje w --bench-video."
    )
    args = parser.parse_args(argv)
    emit_actual_profile(args.profile)
    if args.bench_video is not None:
        return bench_video(args)

    index = json.loads(args.index.read_text(encoding="utf-8"))
    items = sample_images(index, args.per_group, args.face_first, args.seed)
    meta = {
        "dataset": index["dataset"],
        "profile": args.profile,
        "device": args.device,
        "config": args.config,
        "detectors": ["face", "plate"],
        "min_conf": args.min_conf,
        "sample": {"per_group": args.per_group, "face_first": args.face_first, "seed": args.seed},
    }
    old_meta, done = rd.read_results(args.out)
    if old_meta is not None and old_meta != meta:
        print("Plik wyników ma inne ustawienia.", file=sys.stderr)
        return 1
    detectors = build(args.config, args.profile, args.device, args.min_conf)
    loader = rd.ImageLoader(Path(index["dataset_dir"]))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with args.out.open("a", encoding="utf-8") as out:
            if old_meta is None:
                out.write(json.dumps({"_meta": meta}, ensure_ascii=False) + "\n")
            print(f"{args.config}: {len(items)} obrazów, gotowych {len(done)}", flush=True)
            stats = rd.process_images(items, loader, detectors, out, done=done, progress_every=20)
    finally:
        loader.close()
    print(f"Zrobiono {stats['gotowe']} obrazów w {stats['czas_s']} s, błędy: {stats['bledy']}")
    return 0


def _parse_ints(text: str) -> list[int]:
    values = [int(part.strip()) for part in text.split(",") if part.strip()]
    if not values or any(v <= 0 for v in values):
        raise SystemExit("Lista liczb musi zawierać dodatnie całkowite.")
    return values


def time_frames(detectors: dict[str, Any], frames: list[Any], n: int) -> list[float]:
    """Czas (ms) na każdą klatkę, wszystkie detektory; ``full=(i % N == 0)`` jak w README vision."""
    import time

    for detector in detectors.values():
        if hasattr(detector, "reset_state"):
            detector.reset_state()
    times: list[float] = []
    for index, frame in enumerate(frames):
        full = n <= 1 or (index % n == 0)
        started = time.perf_counter()
        for detector in detectors.values():
            detector.detect(frame, index * 33, full=full)
        times.append((time.perf_counter() - started) * 1000.0)
    return times


def summarize_times(times: list[float]) -> dict[str, float | None]:
    ordered = sorted(times)
    median = percentile(ordered, 50)
    p95 = percentile(ordered, 95)
    return {
        "ms_mediana": None if median is None else round(median, 2),
        "ms_p95": None if p95 is None else round(p95, 2),
        "ms_srednia": round(sum(times) / len(times), 2) if times else None,
    }


def bench_video(args: argparse.Namespace) -> int:
    """ms na obraz (mediana, p95) i szczytowy VRAM: baseline i profil dla N oraz wysokości."""
    import tempfile

    import cv2

    if not args.bench_video.is_file():
        print(f"Brak pliku {args.bench_video.name}.", file=sys.stderr)
        return 1
    ns = _parse_ints(args.tiles_n)
    heights = _parse_ints(args.heights)
    configs = [c.strip() for c in args.bench_configs.split(",") if c.strip()]
    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="skala-") as tmp:
        work = Path(tmp)
        for height in heights:
            clip = make_clip(args.bench_video, 0.0, max(2.0, args.frames / 10.0), height, work)
            capture = cv2.VideoCapture(str(clip))
            frames = []
            while len(frames) < args.frames:
                ok, frame = capture.read()
                if not ok:
                    break
                frames.append(frame)
            capture.release()
            if not frames:
                print(f"Nie odczytano klatek dla wysokości {height}.", file=sys.stderr)
                return 1
            for config in configs:
                detectors = build(config, args.profile, args.device, args.min_conf)
                for detector in detectors.values():  # rozgrzewka: ładowanie modeli poza pomiarem
                    detector.detect(frames[0], 0, full=True)
                for n in ns:
                    with PeakVram() as vram:
                        times = time_frames(detectors, frames, n)
                    row = {
                        "konfiguracja": config,
                        "wysokosc": height,
                        "n": n,
                        "klatki": len(frames),
                        **summarize_times(times),
                        "vram_szczyt_mb": None if vram.peak_mb is None else round(vram.peak_mb, 1),
                        "vram_przyrost_mb": None
                        if vram.delta_mb is None
                        else round(vram.delta_mb, 1),
                    }
                    rows.append(row)
                    print(
                        f"{config} {height}p N={n}: mediana {row['ms_mediana']} ms, "
                        f"p95 {row['ms_p95']} ms, VRAM szczyt {row['vram_szczyt_mb']}",
                        flush=True,
                    )
                    write_rows(args, rows)  # zapis po każdym punkcie (przerwana sesja nie traci)
    write_rows(args, rows)
    print(f"Zapisano {args.out}")
    return 0


def write_rows(args: argparse.Namespace, rows: list[dict[str, Any]]) -> None:
    payload = {
        "profile": args.profile,
        "device": args.device,
        "konfiguracje": args.bench_configs,
        "uwagi": "ms na klatkę (twarze+tablice), N = co ile klatek pełny przebieg; "
        "VRAM = szczyt całej karty (pynvml)",
        "wynik": rows,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    raise SystemExit(main())
