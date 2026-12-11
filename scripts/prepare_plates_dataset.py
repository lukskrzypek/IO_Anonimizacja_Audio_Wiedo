#!/usr/bin/env python3
"""Przygotowanie zbioru tablic z Open Images V7 w formacie COCO (czyta go YOLOX).

NIE URUCHAMIAĆ bez zgody zespołu (pobiera dużo danych z sieci). Uruchomienie planowane na maszynie
z GPU (RTX albo Colab). Skrypt napisany w A2.2, jeszcze niewykonany ani nieprzetestowany na
prawdziwych danych.

    python scripts/prepare_plates_dataset.py --out datasets/plates --max-train 8000 --max-val 800 \
        --i-confirm-licenses

Zasady (docs/decyzje.md):
- tylko Open Images V7, klasa „Vehicle registration plate" (MID /m/01jfm_);
- tylko obrazy z licencją CC BY 2.0 w metadanych (pole License), reszta pomijana;
- adnotacje CC BY 4.0, więc obok zbioru powstaje ATTRIBUTION.csv (autor, adres, licencja);
- zbiór treningowy jest rozłączny ze zbiorem testowym: skrypt nie czyta ``data/samples``
  i odmawia zapisu do niego; zbiór testowy to wyłącznie nasze oznaczenia (docs/zbior_testowy.md);
- `val` pochodzi z podziału validation Open Images, nie z naszego zbioru testowego.

UWAGA: adresy plików CSV poniżej pochodzą z pamięci i NIE zostały sprawdzone (niepotwierdzone).
Przed pierwszym uruchomieniem sprawdź je na stronie pobierania Open Images V7 i popraw stałe.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from typing import Any

CLASS_MID = "/m/01jfm_"  # Vehicle registration plate (potwierdzone w liście boxable V7)
CC_BY_2 = "https://creativecommons.org/licenses/by/2.0/"

# NIEPOTWIERDZONE adresy (z pamięci); popraw według strony pobierania V7.
_BASE = "https://storage.googleapis.com/openimages"
SPLITS: dict[str, dict[str, str]] = {
    "train": {
        "boxes": f"{_BASE}/v6/oidv6-train-annotations-bbox.csv",
        "images": f"{_BASE}/2018_04/train/train-images-boxable-with-rotation.csv",
        "s3": "https://open-images-dataset.s3.amazonaws.com/train",
    },
    "val": {
        "boxes": f"{_BASE}/v5/validation-annotations-bbox.csv",
        "images": f"{_BASE}/2018_04/validation/validation-images-with-rotation.csv",
        "s3": "https://open-images-dataset.s3.amazonaws.com/validation",
    },
}

_FORBIDDEN = ("data/samples", "data\\samples")


def check_output_dir(out: Path) -> None:
    """Odmawia zapisu w katalogach zbioru testowego."""
    resolved = out.resolve().as_posix().lower()
    if "data/samples" in resolved or any(m in str(out).lower() for m in _FORBIDDEN):
        raise SystemExit("Katalog wyjściowy nie może leżeć w data/samples (zbiór testowy).")


def _download(url: str, target: Path) -> None:
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "anon-plates-prep/0.1"})
    with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
        target.write_bytes(response.read())


def _rows(path: Path) -> Iterator[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        yield from csv.DictReader(handle)


def collect_boxes(boxes_csv: Path) -> dict[str, list[tuple[float, float, float, float]]]:
    """ImageID -> ramki znormalizowane (xmin, xmax, ymin, ymax); bez grup i rysunków."""
    result: dict[str, list[tuple[float, float, float, float]]] = {}
    for row in _rows(boxes_csv):
        if row["LabelName"] != CLASS_MID:
            continue
        if row.get("IsGroupOf") == "1" or row.get("IsDepiction") == "1":
            continue
        result.setdefault(row["ImageID"], []).append(
            (float(row["XMin"]), float(row["XMax"]), float(row["YMin"]), float(row["YMax"]))
        )
    return result


def to_coco_box(box: tuple[float, float, float, float], width: int, height: int) -> list[float]:
    """(xmin, xmax, ymin, ymax) znormalizowane -> COCO ``[x, y, w, h]`` w pikselach."""
    xmin, xmax, ymin, ymax = box
    return [xmin * width, ymin * height, (xmax - xmin) * width, (ymax - ymin) * height]


def build_split(
    name: str, out: Path, limit: int, cache: Path, attribution: list[dict[str, str]]
) -> dict[str, Any]:
    import cv2
    import numpy as np

    urls = SPLITS[name]
    boxes_csv = cache / f"{name}_boxes.csv"
    images_csv = cache / f"{name}_images.csv"
    _download(urls["boxes"], boxes_csv)
    _download(urls["images"], images_csv)
    boxes = collect_boxes(boxes_csv)
    images: list[dict[str, Any]] = []
    annotations: list[dict[str, Any]] = []
    image_dir = out / f"{name}2017"
    image_dir.mkdir(parents=True, exist_ok=True)
    for row in _rows(images_csv):
        image_id = row["ImageID"]
        if image_id not in boxes or row.get("License") != CC_BY_2:
            continue
        if len(images) >= limit:
            break
        target = image_dir / f"{image_id}.jpg"
        try:
            _download(f"{urls['s3']}/{image_id}.jpg", target)
        except OSError:
            continue
        decoded = cv2.imdecode(np.fromfile(str(target), dtype=np.uint8), cv2.IMREAD_COLOR)
        if decoded is None:
            target.unlink(missing_ok=True)
            continue
        height, width = decoded.shape[:2]
        coco_id = len(images) + 1
        images.append({"id": coco_id, "file_name": target.name, "width": width, "height": height})
        for box in boxes[image_id]:
            x, y, w, h = to_coco_box(box, width, height)
            annotations.append(
                {
                    "id": len(annotations) + 1,
                    "image_id": coco_id,
                    "category_id": 1,
                    "bbox": [x, y, w, h],
                    "area": w * h,
                    "iscrowd": 0,
                }
            )
        attribution.append(
            {
                "split": name,
                "image_id": image_id,
                "author": row.get("Author", ""),
                "landing_url": row.get("OriginalLandingURL", ""),
                "license": row.get("License", ""),
            }
        )
    return {
        "images": images,
        "annotations": annotations,
        "categories": [{"id": 1, "name": "plate"}],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Open Images V7 (tablice) -> COCO dla YOLOX.")
    parser.add_argument("--out", type=Path, required=True, help="Katalog wyjściowy zbioru.")
    parser.add_argument("--cache", type=Path, default=Path("datasets/_cache"))
    parser.add_argument("--max-train", type=int, default=8000)
    parser.add_argument("--max-val", type=int, default=800)
    parser.add_argument(
        "--i-confirm-licenses",
        action="store_true",
        help="Potwierdzam przeczytanie sekcji licencji w docs/decyzje.md.",
    )
    args = parser.parse_args(argv)
    check_output_dir(args.out)
    check_output_dir(args.cache)
    if not args.i_confirm_licenses:
        print(
            "Dodaj --i-confirm-licenses po sprawdzeniu licencji (docs/decyzje.md).", file=sys.stderr
        )
        return 1
    if args.max_train <= 0 or args.max_val <= 0:
        print("Limity muszą być dodatnie.", file=sys.stderr)
        return 1
    attribution: list[dict[str, str]] = []
    (args.out / "annotations").mkdir(parents=True, exist_ok=True)
    for split, limit, ann_name in (
        ("train", args.max_train, "instances_train2017.json"),
        ("val", args.max_val, "instances_val2017.json"),
    ):
        coco = build_split(split, args.out, limit, args.cache, attribution)
        (args.out / "annotations" / ann_name).write_text(json.dumps(coco), encoding="utf-8")
        print(f"{split}: {len(coco['images'])} obrazów, {len(coco['annotations'])} tablic")
    with (args.out / "ATTRIBUTION.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=["split", "image_id", "author", "landing_url", "license"]
        )
        writer.writeheader()
        writer.writerows(attribution)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
