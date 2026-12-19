#!/usr/bin/env python3
"""Arkusz wycinków: GT twarzy NIEZNALEZIONE przez detektor (do oceny wzrokowej, czy to twarze).

    python scripts/crops_missed.py --pred <plik.jsonl> --group switzerland --n 24

Zapis do `data/samples/public/debug/` (poza repo). Wycinek = GT z marginesem 100%, skala x4.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

import cv2
import numpy as np

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))
sys.path.insert(0, str(_ROOT / "scripts"))

import eval_detections as ev  # noqa: E402

CONVERTED = _ROOT / "data" / "samples" / "public" / "converted" / "pp4av"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pred", type=Path, required=True)
    parser.add_argument("--group", required=True)
    parser.add_argument("--n", type=int, default=24)
    parser.add_argument("--min-conf", type=float, default=0.3)
    parser.add_argument("--hits", action="store_true", help="pokaż trafione zamiast pominiętych")
    args = parser.parse_args()
    index = json.loads((CONVERTED / "index.json").read_text(encoding="utf-8"))
    results = ev.load_jsonl_results(args.pred)
    root = Path(index["dataset_dir"])
    cells: list[np.ndarray] = []
    pool: list[tuple[dict, object]] = []  # type: ignore[type-arg]
    for item in index["images"]:
        if item["group"] != args.group or item["id"] not in results.predictions:
            continue
        truth, _ = ev.load_detections(
            CONVERTED / "annotations" / item["split"] / f"{item['id']}.json"
        )
        faces = [d for d in truth if d.type == "face"]
        preds = [
            p
            for p in results.predictions[item["id"]]
            if p.type == "face" and p.confidence >= args.min_conf
        ]
        matched = {t for t, _p in ev.match_detections(faces, preds, iou_threshold=0.3)}
        for number, det in enumerate(faces):
            if (number in matched) == args.hits:
                pool.append((item, det))
    random.Random(1).shuffle(pool)
    for item, det in pool[: args.n]:
        image = cv2.imread(str(root / item["image"]))
        h, w = image.shape[:2]
        x, y, bw, bh = det.bbox  # type: ignore[attr-defined]
        cx, cy = (x + bw / 2) * w, (y + bh / 2) * h
        half = max(bw * w, bh * h)  # margines 100%: wycinek = 2x większy bok
        x0, y0 = int(max(0, cx - half)), int(max(0, cy - half))
        x1, y1 = int(min(w, cx + half)), int(min(h, cy + half))
        crop = cv2.resize(image[y0:y1, x0:x1], (192, 192), interpolation=cv2.INTER_CUBIC)
        # ramka GT w układzie wycinka
        sx, sy = 192 / max(1, x1 - x0), 192 / max(1, y1 - y0)
        cv2.rectangle(
            crop,
            (int((x * w - x0) * sx), int((y * h - y0) * sy)),
            (int(((x + bw) * w - x0) * sx), int(((y + bh) * h - y0) * sy)),
            (0, 200, 0),
            1,
        )
        cells.append(crop)
    if not cells:
        print("Brak wycinków.")
        return 0
    while len(cells) % 6:
        cells.append(np.zeros_like(cells[0]))
    rows = [np.hstack(cells[i : i + 6]) for i in range(0, len(cells), 6)]
    out_dir = _ROOT / "data" / "samples" / "public" / "debug"
    out_dir.mkdir(parents=True, exist_ok=True)
    name = f"wycinki_{'trafione' if args.hits else 'pominiete'}_{args.group}.jpg"
    cv2.imwrite(str(out_dir / name), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 88])
    print(f"Zapisano {name} ({min(len(pool), args.n)} z {len(pool)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
