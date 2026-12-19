#!/usr/bin/env python3
"""Rysuje GT (zielone) i wykrycia (czerwone, z pewnością) na obrazach zbioru z `index.json`.

    python scripts/visualize_eval.py --pred data/samples/public/converted/pp4av/skala_baseline.jsonl

Domyślnie 30 obrazów `dev` i 30 `test` (po 10 z trzech podfolderów z największą liczbą obrazów
z twarzą), wybór losowy ze stałym ziarnem spośród obrazów z oznaczeniami i wykryciami w pliku.
Wynik: `data/samples/public/debug/` (poza repo; `data/samples` jest w `.gitignore`).
Obrazy skalowane do szerokości `--max-width`. Etykiety: F = twarz, P = tablica.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

import cv2
import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))
sys.path.insert(0, str(_ROOT / "scripts"))

import eval_detections as ev  # noqa: E402

DEFAULT_INDEX = _ROOT / "data" / "samples" / "public" / "converted" / "pp4av" / "index.json"
DEFAULT_OUT = _ROOT / "data" / "samples" / "public" / "debug"
GREEN = (0, 200, 0)
RED = (0, 0, 255)


def pick_images(
    index: dict[str, Any], split: str, per_group: int, groups: int, seed: int
) -> list[dict[str, Any]]:
    """Po `per_group` obrazów z `groups` podfolderów danego splitu (tylko obrazy z GT)."""
    rng = random.Random(seed)
    by_group: dict[str, list[dict[str, Any]]] = {}
    for item in index["images"]:
        if item["split"] == split and sum(item["objects"].values()) > 0:
            by_group.setdefault(item["group"], []).append(item)
    # podfoldery z największą liczbą obrazów z twarzą (nocne bez twarzy nie mają czego pokazać)
    names = sorted(
        by_group,
        key=lambda g: (-sum(1 for i in by_group[g] if i["objects"].get("face")), g),
    )[:groups]
    chosen: list[dict[str, Any]] = []
    for name in names:
        pool = sorted(by_group[name], key=lambda i: i["id"])
        # preferuj obrazy z twarzą (to je podejrzewamy), ale zostaw też same tablice
        faces = [i for i in pool if i["objects"].get("face")]
        rest = [i for i in pool if not i["objects"].get("face")]
        take = rng.sample(faces, min(len(faces), per_group - min(2, per_group)))
        take += rng.sample(rest, min(len(rest), per_group - len(take)))
        if len(take) < per_group:
            leftover = [i for i in pool if i not in take]
            take += rng.sample(leftover, min(len(leftover), per_group - len(take)))
        chosen.extend(sorted(take, key=lambda i: i["id"]))
    return chosen


def draw(
    image: np.ndarray,
    truth: list[Any],
    preds: list[Any],
    threshold: float,
    max_width: int,
) -> np.ndarray:
    height, width = image.shape[:2]
    scale = min(1.0, max_width / width)
    if scale < 1.0:
        image = cv2.resize(image, (round(width * scale), round(height * scale)), cv2.INTER_AREA)
    out_h, out_w = image.shape[:2]
    letter = {"face": "F", "plate": "P"}
    for det in truth:
        x, y, w, h = det.bbox
        p1, p2 = (
            (round(x * out_w), round(y * out_h)),
            (round((x + w) * out_w), round((y + h) * out_h)),
        )
        cv2.rectangle(image, p1, p2, GREEN, 2)
    for det in preds:
        if det.confidence < threshold:
            continue
        x, y, w, h = det.bbox
        p1, p2 = (
            (round(x * out_w), round(y * out_h)),
            (round((x + w) * out_w), round((y + h) * out_h)),
        )
        cv2.rectangle(image, p1, p2, RED, 1)
        label = f"{letter.get(det.type, '?')}{det.confidence:.2f}"
        cv2.putText(
            image, label, (p1[0], max(10, p1[1] - 3)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, RED, 1
        )
    legend = f"zielone=GT({len(truth)}) czerwone=wykrycia>= {threshold}"
    cv2.putText(image, legend, (5, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 2)
    cv2.putText(image, legend, (5, 15), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 1)
    return image


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    parser.add_argument("--pred", type=Path, required=True, help="JSONL z run_detectors.py")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--threshold", type=float, default=0.3, help="próg rysowania wykryć")
    parser.add_argument("--per-group", type=int, default=10)
    parser.add_argument("--groups", type=int, default=3, help="ile podfolderów na split")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-width", type=int, default=1600)
    args = parser.parse_args(argv)

    resolved = args.out.resolve()
    samples = (_ROOT / "data" / "samples").resolve()
    if samples not in resolved.parents and resolved != samples:
        print("Wynik zapisuję tylko w data/samples/ (poza gitem).", file=sys.stderr)
        return 1
    index = json.loads(args.index.read_text(encoding="utf-8"))
    results = ev.load_jsonl_results(args.pred)
    # tylko obrazy, które mają wykrycia w pliku (przebieg może dotyczyć próbki, nie całego zbioru)
    index = {**index, "images": [i for i in index["images"] if i["id"] in results.predictions]}
    dataset_dir = Path(index["dataset_dir"])
    args.out.mkdir(parents=True, exist_ok=True)
    written = 0
    for split in ("dev", "test"):
        for item in pick_images(index, split, args.per_group, args.groups, args.seed):
            image = cv2.imread(str(dataset_dir / item["image"]))
            if image is None or item["id"] not in results.predictions:
                continue
            truth, _ = ev.load_detections(
                args.index.parent / "annotations" / split / f"{item['id']}.json"
            )
            canvas = draw(
                image, truth, results.predictions[item["id"]], args.threshold, args.max_width
            )
            target = args.out / f"{split}__{item['id']}.jpg"
            cv2.imwrite(str(target), canvas, [cv2.IMWRITE_JPEG_QUALITY, 85])
            written += 1
    print(f"Zapisano {written} obrazów w {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
