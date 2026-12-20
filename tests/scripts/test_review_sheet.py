"""scripts/review_sheet.py: znaczniki czasu, ziarno i lista wyciszeń (bez treści nagrania)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import review_sheet as rs

SAMPLES = Path(__file__).resolve().parents[2] / "data" / "samples"
DEMO = SAMPLES / "demo_clip_pl.mp4"


def test_detected_timestamps_are_midpoints_and_capped() -> None:
    items = [
        {"type": "face", "start_ms": 0, "end_ms": 100, "status": "auto"},
        {"type": "text", "start_ms": 1000, "end_ms": 1400, "status": "auto"},
        {"type": "plate", "start_ms": 2000, "end_ms": 2000, "status": "auto"},
        {"type": "speech_pii", "start_ms": 10, "end_ms": 20, "status": "auto"},
    ]
    video = rs.video_detections(items)
    stamps = rs.detected_timestamps(video, limit=2)
    assert stamps == [50, 2000]


def test_empty_timestamps_are_stable_for_same_file_and_seed() -> None:
    items = [{"type": "face", "start_ms": 0, "end_ms": 500, "status": "auto"}]
    first = rs.empty_timestamps(items, duration_ms=2000, count=3, seed=42, step_ms=200)
    second = rs.empty_timestamps(items, duration_ms=2000, count=3, seed=42, step_ms=200)
    other = rs.empty_timestamps(items, duration_ms=2000, count=3, seed=7, step_ms=200)
    assert first == second
    assert first != other
    assert all(t >= 600 for t in first)


def test_mute_ranges_skip_rejected_and_video() -> None:
    items = [
        {"type": "speech_pii", "start_ms": 100, "end_ms": 400, "status": "auto"},
        {"type": "voice", "start_ms": 500, "end_ms": 800, "status": "rejected"},
        {"type": "face", "start_ms": 0, "end_ms": 50, "status": "auto"},
    ]
    assert rs.audio_mute_ranges(items) == [(100, 400, "speech_pii")]


@pytest.mark.skipif(not DEMO.is_file(), reason="brak data/samples/demo_clip_pl.mp4")
def test_sheet_from_demo_clip(tmp_path: Path) -> None:
    detections = [
        {
            "id": "det_0001",
            "type": "text",
            "start_ms": 3000,
            "end_ms": 4000,
            "bbox": [0.1, 0.1, 0.2, 0.2],
            "status": "auto",
        },
        {
            "id": "det_a0001",
            "type": "speech_pii",
            "start_ms": 1200,
            "end_ms": 1800,
            "bbox": None,
            "status": "auto",
        },
    ]
    det_path = tmp_path / "det.json"
    det_path.write_text(json.dumps(detections), encoding="utf-8")
    png = tmp_path / "review.png"
    stats = rs.build_sheet(
        DEMO,
        DEMO,
        detections,
        png,
        seed=42,
        max_detected=4,
        random_empty=3,
    )
    assert png.is_file() and png.stat().st_size > 0
    assert stats["klatki_z_wykryciami"] >= 1
    mute = tmp_path / "mute.txt"
    rs.write_mute_list(rs.audio_mute_ranges(detections), mute)
    text = mute.read_text(encoding="utf-8")
    assert "1200\t1800\tspeech_pii" in text
    assert "3000" not in text
