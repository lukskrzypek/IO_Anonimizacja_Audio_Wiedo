#!/usr/bin/env python3
"""Uruchamia detektory twarzy i tablic na nagraniu lub obrazie; zapisuje JSON dla ewaluacji.

    python scripts/run_detectors.py data/samples/wywiad_01.mp4 -o wykrycia.json --step-ms 500
    python scripts/eval_detections.py data/samples/annotations/wywiad_01.json wykrycia.json

Profil: ``APP_PROFILE`` (domyślnie dev). Wykrycia to pojedyncze klatki (``start_ms`` = ``end_ms``);
do porównania z oznaczeniami odcinkowymi użyj ``--span-ms`` (odcinek wokół klatki).
Czas i liczba wykryć trafiają do logu ``perf``; ścieżek ani obrazów w logu nie ma.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from dataclasses import replace
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

import cv2  # noqa: E402

from core.types import Detection  # noqa: E402
from vision.detectors import build_detectors  # noqa: E402

_IMAGES = {".jpg", ".jpeg", ".png", ".bmp"}


def _iter_frames(path: Path, step_ms: int):  # type: ignore[no-untyped-def]
    if path.suffix.lower() in _IMAGES:
        image = cv2.imread(str(path))
        if image is None:
            raise SystemExit("Nie udało się odczytać obrazu.")
        yield 0, image
        return
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise SystemExit("Nie udało się otworzyć nagrania.")
    t_ms = 0
    try:
        while True:
            capture.set(cv2.CAP_PROP_POS_MSEC, t_ms)
            ok, frame = capture.read()
            if not ok:
                break
            yield t_ms, frame
            t_ms += step_ms
    finally:
        capture.release()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Detekcja twarzy i tablic -> JSON.")
    parser.add_argument("media", type=Path, help="Nagranie (MP4/MOV) lub obraz (JPG/PNG).")
    parser.add_argument("--output", "-o", type=Path, required=True, help="Plik JSON z wykryciami.")
    parser.add_argument("--step-ms", type=int, default=500, help="Odstęp między klatkami (ms).")
    parser.add_argument(
        "--span-ms", type=int, default=0, help="Szerokość odcinka wokół klatki (ms), 0 = chwila."
    )
    parser.add_argument("--types", nargs="+", default=["face", "plate"], choices=["face", "plate"])
    args = parser.parse_args(argv)
    if args.step_ms <= 0 or args.span_ms < 0:
        print("--step-ms musi być dodatnie, --span-ms nieujemne.", file=sys.stderr)
        return 1
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    detectors = build_detectors()
    found: list[Detection] = []
    for t_ms, frame in _iter_frames(args.media, args.step_ms):
        for kind in args.types:
            for item in detectors[kind].detect(frame, t_ms):
                found.append(
                    replace(
                        item,
                        id=f"det_{len(found):05d}",
                        start_ms=max(0, t_ms - args.span_ms // 2),
                        end_ms=t_ms + args.span_ms // 2,
                    )
                )
    payload = {"media": args.media.name, "detections": [item.to_dict() for item in found]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
