#!/usr/bin/env python3
"""Składa klip testowy: próbka wideo + mowa TTS (data/samples/speech_pl.wav) + napisy w kadrze.

    python scripts/make_demo_clip.py                 # data/samples/demo_clip_pl.mp4
    python scripts/make_demo_clip.py --out inny.mp4

Obok klipu powstaje `data/samples/annotations/demo_clip_pl.json`: przedziały zdań z danymi
osobowymi (z adnotacji TTS) oraz napisy z czasem i prostokątem (piksele i znormalizowane).
Dane osobowe w TTS są wymyślone. Klip jest syntetyczny, więc wyniki na nim nie mierzą celów
skuteczności (FR-05/FR-07), tylko sprawdzają przepływ pipeline.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import text_clips as tc  # noqa: E402

SAMPLES = ROOT / "data" / "samples"
VIDEO_SOURCE = SAMPLES / "video1.mp4"
SPEECH = SAMPLES / "speech_pl.wav"
SPEECH_ANNOTATIONS = SAMPLES / "annotations" / "speech_pl.json"
DEFAULT_OUT = SAMPLES / "demo_clip_pl.mp4"
WIDTH, HEIGHT = 1280, 720
AUDIO_RATE = 44100
AUDIO_BITRATE = "96k"

# (napis, rozmiar, x, y, od_ms, do_ms) w układzie 720p
OVERLAYS = (
    ("Tel. 600 123 456", 48, 60, 60, 3000, 9000),
    ("Zażółć gęślą jaźń", 56, 60, 560, 12000, 20000),
)


def _run(command: list[str]) -> None:
    completed = subprocess.run(
        command, capture_output=True, check=False, text=True, encoding="utf-8", errors="replace"
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr[-300:])


def build(out: Path) -> dict[str, object]:
    if not tc.ffmpeg_available():
        raise SystemExit("Brak ffmpeg albo czcionki systemowej (Arial/DejaVu).")
    for needed in (VIDEO_SOURCE, SPEECH, SPEECH_ANNOTATIONS):
        if not needed.is_file():
            raise SystemExit(f"Brak próbki: {needed}")
    speech = json.loads(SPEECH_ANNOTATIONS.read_text(encoding="utf-8"))
    duration_ms = int(speech["duration_ms"])
    out.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        chains = []
        for index, (text, size, x, y, start, end) in enumerate(OVERLAYS):
            item = tc.TextItem(text, size, x, y)
            draw = tc._drawtext(item, workdir, index)
            chains.append(f"{draw}:enable='between(t,{start / 1000},{end / 1000})'")
        video_filter = ",".join([f"scale={WIDTH}:{HEIGHT},fps=25", *chains])
        _run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
             "-t", f"{duration_ms / 1000:.3f}", "-i", str(VIDEO_SOURCE), "-i", str(SPEECH),
             "-map", "0:v:0", "-map", "1:a:0", "-vf", video_filter,
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-ar", str(AUDIO_RATE), "-ac", "1", "-b:a", AUDIO_BITRATE,
             "-t", f"{duration_ms / 1000:.3f}", str(out)]
        )  # fmt: skip

    texts = []
    for text, size, x, y, start, end in OVERLAYS:
        box = tc.ground_truth(WIDTH, HEIGHT, tc.TextItem(text, size, x, y))
        texts.append(
            {
                "text": text,
                "start_ms": start,
                "end_ms": end,
                "box_px": list(box),
                "bbox": [
                    box[0] / WIDTH,
                    box[1] / HEIGHT,
                    (box[2] - box[0]) / WIDTH,
                    (box[3] - box[1]) / HEIGHT,
                ],
            }
        )
    pii = [
        {
            "start_ms": sentence["start_ms"],
            "end_ms": sentence["end_ms"],
            "labels": [entry["label"] for entry in sentence["pii"]],
        }
        for sentence in speech["sentences"]
        if sentence["has_pii"]
    ]
    annotations: dict[str, object] = {
        "schema_version": 1,
        "synthetic": True,
        "file": out.name,
        "video_source": VIDEO_SOURCE.name,
        "speech_source": SPEECH.name,
        "size": [WIDTH, HEIGHT],
        "duration_ms": duration_ms,
        "audio": {
            "codec": "aac",
            "sample_rate": AUDIO_RATE,
            "channels": 1,
            "bitrate": AUDIO_BITRATE,
        },
        "texts": texts,
        "pii_sentences": pii,
    }
    return annotations


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    annotations = build(args.out)
    target = SAMPLES / "annotations" / f"{args.out.stem}.json"
    target.write_text(
        json.dumps(annotations, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Klip: {args.out}\nAdnotacje: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
