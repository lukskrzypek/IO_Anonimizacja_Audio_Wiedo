#!/usr/bin/env python3
"""Arkusz kontrolny: oryginał | wynik dla klatek z wykryciami i bez wykryć.

    python scripts/review_sheet.py --original data/samples/video1.mp4 ^
        --result data/samples/public/debug/video1_anonymized.mp4 ^
        --detections data/samples/public/debug/video1_detections.json ^
        --out-dir data/samples/public/debug

Zapis poza repo: PNG z parami klatek oraz lista przedziałów wyciszenia audio (ms).
Losowe klatki bez wykryć: ten sam plik i stałe ziarno dają ten sam zestaw.
Na stdout tylko liczby, bez treści nagrania.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

VIDEO_TYPES = frozenset({"face", "plate", "text"})
AUDIO_TYPES = frozenset({"speech_pii", "voice"})
DEFAULT_SEED = 42
DEFAULT_MAX_DETECTED = 24
DEFAULT_RANDOM_EMPTY = 8
THUMB_W = 320


def load_detections(path: Path) -> list[dict[str, Any]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise SystemExit("Plik detekcji musi być listą.")
    out: list[dict[str, Any]] = []
    for item in raw:
        if isinstance(item, dict) and "type" in item and "start_ms" in item:
            out.append(item)
    return out


def video_detections(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in items if item.get("type") in VIDEO_TYPES]


def audio_mute_ranges(items: list[dict[str, Any]]) -> list[tuple[int, int, str]]:
    ranges: list[tuple[int, int, str]] = []
    for item in items:
        if item.get("type") not in AUDIO_TYPES:
            continue
        if item.get("status") == "rejected":
            continue
        start = int(item["start_ms"])
        end = int(item["end_ms"])
        kind = str(item.get("type"))
        ranges.append((start, end, kind))
    ranges.sort()
    return ranges


def _covers(item: dict[str, Any], t_ms: int) -> bool:
    return int(item["start_ms"]) <= t_ms <= int(item["end_ms"])


def detected_timestamps(items: list[dict[str, Any]], limit: int) -> list[int]:
    stamps = sorted({(int(item["start_ms"]) + int(item["end_ms"])) // 2 for item in items})
    if len(stamps) <= limit:
        return stamps
    if limit <= 0:
        return []
    step = (len(stamps) - 1) / (limit - 1) if limit > 1 else 0
    picked = [stamps[round(i * step)] for i in range(limit)]
    # unique preserve order
    seen: set[int] = set()
    unique: list[int] = []
    for value in picked:
        if value not in seen:
            seen.add(value)
            unique.append(value)
    return unique


def empty_timestamps(
    items: list[dict[str, Any]],
    duration_ms: int,
    count: int,
    seed: int,
    step_ms: int = 200,
) -> list[int]:
    if duration_ms <= 0 or count <= 0:
        return []
    candidates = [
        t for t in range(0, duration_ms, step_ms) if not any(_covers(item, t) for item in items)
    ]
    rng = random.Random(seed)
    if len(candidates) <= count:
        return candidates
    return sorted(rng.sample(candidates, count))


def _open_capture(path: Path) -> Any:
    import cv2

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise SystemExit(f"Nie można otworzyć pliku {path.name}.")
    capture.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
    return capture


def _frame_at(capture: Any, t_ms: int, fps: float) -> np.ndarray[Any, Any] | None:
    import cv2

    if fps <= 0:
        return None
    index = max(0, int(round(t_ms * fps / 1000.0)))
    capture.set(cv2.CAP_PROP_POS_FRAMES, index)
    ok, frame = capture.read()
    if not ok or frame is None:
        capture.set(cv2.CAP_PROP_POS_MSEC, float(t_ms))
        ok, frame = capture.read()
    if not ok or frame is None:
        return None
    return np.asarray(frame)


def _thumb(frame: np.ndarray[Any, Any], width: int) -> np.ndarray[Any, Any]:
    import cv2

    height, src_w = frame.shape[:2]
    if src_w <= 0:
        return frame
    new_h = max(1, int(round(height * width / src_w)))
    return np.asarray(cv2.resize(frame, (width, new_h), interpolation=cv2.INTER_AREA))


def _pair_row(
    left: np.ndarray[Any, Any] | None,
    right: np.ndarray[Any, Any] | None,
    caption: str,
) -> np.ndarray[Any, Any]:
    import cv2

    blank = np.zeros((int(THUMB_W * 9 / 16), THUMB_W, 3), dtype=np.uint8)
    a = _thumb(left, THUMB_W) if left is not None else blank
    b = _thumb(right, THUMB_W) if right is not None else blank
    h = max(a.shape[0], b.shape[0])

    def pad(img: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
        if img.shape[0] == h:
            return img
        canvas = np.zeros((h, img.shape[1], 3), dtype=np.uint8)
        canvas[: img.shape[0], : img.shape[1]] = img
        return canvas

    row = np.hstack([pad(a), pad(b)])
    bar = np.zeros((28, row.shape[1], 3), dtype=np.uint8)
    cv2.putText(
        bar,
        caption,
        (8, 20),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.5,
        (255, 255, 255),
        1,
        cv2.LINE_AA,
    )
    return np.vstack([bar, row])


def _duration_ms(path: Path) -> int:
    capture = _open_capture(path)
    try:
        import cv2

        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
        frames = float(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0)
        if fps > 0 and frames > 0:
            return int(round(frames * 1000.0 / fps))
        msec = float(capture.get(cv2.CAP_PROP_POS_AVI_RATIO) or 0.0)
        return int(msec)
    finally:
        capture.release()


def build_sheet(
    original: Path,
    result: Path,
    detections: list[dict[str, Any]],
    out_png: Path,
    seed: int,
    max_detected: int,
    random_empty: int,
) -> dict[str, int]:
    import cv2

    video_items = video_detections(detections)
    duration = min(_duration_ms(original), _duration_ms(result) or _duration_ms(original))
    detected_ts = detected_timestamps(video_items, max_detected)
    empty_ts = empty_timestamps(video_items, duration, random_empty, seed)
    cap_o = _open_capture(original)
    cap_r = _open_capture(result)
    rows: list[np.ndarray[Any, Any]] = []
    try:
        fps_o = float(cap_o.get(cv2.CAP_PROP_FPS) or 0.0)
        fps_r = float(cap_r.get(cv2.CAP_PROP_FPS) or 0.0)
        for t_ms in detected_ts:
            rows.append(
                _pair_row(
                    _frame_at(cap_o, t_ms, fps_o),
                    _frame_at(cap_r, t_ms, fps_r),
                    f"wykrycie t={t_ms} ms   oryginal | wynik",
                )
            )
        for t_ms in empty_ts:
            rows.append(
                _pair_row(
                    _frame_at(cap_o, t_ms, fps_o),
                    _frame_at(cap_r, t_ms, fps_r),
                    f"bez wykryc t={t_ms} ms   oryginal | wynik",
                )
            )
    finally:
        cap_o.release()
        cap_r.release()
    if not rows:
        raise SystemExit("Brak klatek do arkusza.")
    width = max(row.shape[1] for row in rows)
    padded = []
    for row in rows:
        if row.shape[1] == width:
            padded.append(row)
            continue
        canvas = np.zeros((row.shape[0], width, 3), dtype=np.uint8)
        canvas[:, : row.shape[1]] = row
        padded.append(canvas)
    sheet = np.vstack(padded)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(out_png), sheet):
        raise SystemExit("Nie zapisano arkusza PNG.")
    return {
        "klatki_z_wykryciami": len(detected_ts),
        "klatki_bez_wykryc": len(empty_ts),
        "wiersze": len(rows),
    }


def write_mute_list(ranges: list[tuple[int, int, str]], path: Path) -> None:
    lines = ["start_ms\tend_ms\ttyp"]
    for start, end, kind in ranges:
        lines.append(f"{start}\t{end}\t{kind}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--detections", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--max-detected", type=int, default=DEFAULT_MAX_DETECTED)
    parser.add_argument("--random-empty", type=int, default=DEFAULT_RANDOM_EMPTY)
    parser.add_argument("--prefix", default=None)
    args = parser.parse_args()
    detections = load_detections(args.detections)
    prefix = args.prefix or args.original.stem
    png = args.out_dir / f"{prefix}_review.png"
    mute_path = args.out_dir / f"{prefix}_mute.txt"
    stats = build_sheet(
        args.original,
        args.result,
        detections,
        png,
        args.seed,
        args.max_detected,
        args.random_empty,
    )
    ranges = audio_mute_ranges(detections)
    write_mute_list(ranges, mute_path)
    print(
        json.dumps(
            {
                "arkusz": str(png),
                "wyciszenia": len(ranges),
                **stats,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
