"""Wideo: scalanie wykryć w odcinki, dwuprzebiegowe maskowanie pliku i wpięcie w pipeline."""

from __future__ import annotations

import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytest.importorskip("cv2")

import cv2  # noqa: E402

from core.config import JobConfig, ProfileConfig  # noqa: E402
from core.pipeline import run_pipeline  # noqa: E402
from core.registry import (  # noqa: E402
    register_video,
    set_plates_active,
    set_text_active,
    stub_process_video,
)
from core.types import Detection  # noqa: E402
from vision import video  # noqa: E402
from vision.settings import settings_from_dict  # noqa: E402
from vision.video import SegmentBuilder, detect_video, mask_video, process_video  # noqa: E402

BOX = (0.4, 0.3, 0.2, 0.3)


def _det(kind: str, bbox: tuple[float, float, float, float], t_ms: int = 0) -> Detection:
    return Detection(
        id="x",
        type=kind,
        start_ms=t_ms,
        end_ms=t_ms,
        bbox=bbox,
        track_id=None,
        confidence=0.9,
        label=None,
        status="auto",
    )


class _FakeDetector:
    """Zwraca stałą ramkę w oknie czasowym [on_ms, off_ms]."""

    def __init__(self, kind: str, on_ms: int, off_ms: int) -> None:
        self.type = kind
        self._on = on_ms
        self._off = off_ms

    def detect(self, frame: np.ndarray[Any, Any], t_ms: int = 0) -> list[Detection]:
        if self._on <= t_ms <= self._off:
            return [_det(self.type, BOX, t_ms)]
        return []


@pytest.fixture(autouse=True)
def _registry_default() -> Iterator[None]:
    register_video(stub_process_video)
    set_plates_active(lambda: False)
    set_text_active(lambda: False)
    yield
    register_video(stub_process_video)
    set_plates_active(lambda: False)
    set_text_active(lambda: False)


@pytest.fixture(scope="module")
def clip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("Brak ffmpeg albo ffprobe na PATH.")
    path = tmp_path_factory.mktemp("vision_media") / "clip.mp4"
    completed = subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=10:duration=3",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
            "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "32k", str(path),
        ],
        capture_output=True,
        check=False,
    )  # fmt: skip
    assert completed.returncode == 0, completed.stderr.decode("utf-8", "replace")
    return path


def _read(path: Path) -> list[np.ndarray[Any, Any]]:
    capture = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        frames.append(frame)
    capture.release()
    return frames


def _region_diff(a: np.ndarray[Any, Any], b: np.ndarray[Any, Any], inside: bool) -> float:
    h, w = a.shape[:2]
    x0, y0 = int(BOX[0] * w), int(BOX[1] * h)
    x1, y1 = int((BOX[0] + BOX[2]) * w), int((BOX[1] + BOX[3]) * h)
    diff = np.abs(a.astype(int) - b.astype(int))
    if inside:
        return float(diff[y0:y1, x0:x1].mean())
    mask = np.ones(diff.shape[:2], dtype=bool)
    pad_x, pad_y = int(0.1 * w), int(0.1 * h)
    mask[max(0, y0 - pad_y) : y1 + pad_y, max(0, x0 - pad_x) : x1 + pad_x] = False
    return float(diff[mask].mean())


def test_segments_merge_moving_box_and_split_on_gap() -> None:
    builder = SegmentBuilder(hold_ms=200, stride_ms=100, merge_iou=0.3)
    for step, t_ms in enumerate(range(0, 500, 100)):
        shift = 0.01 * step
        builder.add_frame(t_ms, [_det("face", (0.4 + shift, 0.3, 0.2, 0.3), t_ms)])
    builder.add_frame(1500, [_det("face", (0.4, 0.3, 0.2, 0.3), 1500)])  # po przerwie
    builder.add_frame(1500, [_det("plate", (0.1, 0.8, 0.1, 0.05), 1500)])
    result = builder.finish()
    faces = [d for d in result if d.type == "face"]
    assert len(faces) == 2 and len(result) == 3
    first = faces[0]
    assert (first.start_ms, first.end_ms) == (0, 400 + 200)
    assert first.bbox is not None and first.bbox[2] > 0.2  # suma ramek jest szersza
    assert len({d.id for d in result}) == 3
    assert all(d.status == "auto" for d in result)


def test_segments_hold_bridges_short_misses() -> None:
    builder = SegmentBuilder(hold_ms=300, stride_ms=100, merge_iou=0.3)
    builder.add_frame(0, [_det("face", BOX)])
    builder.add_frame(100, [])
    builder.add_frame(200, [])
    builder.add_frame(300, [_det("face", BOX)])
    assert len(builder.finish()) == 1


@pytest.mark.slow
def test_mask_video_changes_only_detected_window(clip: Path, tmp_path: Path) -> None:
    settings = settings_from_dict({})
    detections = detect_video(str(clip), [_FakeDetector("face", 500, 1500)], settings)
    assert len(detections) == 1
    item = detections[0]
    assert (item.start_ms, item.end_ms) == (500, 1800)
    output = tmp_path / "masked.mp4"
    assert mask_video(str(clip), str(output), detections, settings) > 0
    before, after = _read(clip), _read(output)
    assert len(after) == len(before) == 30
    assert after[0].shape == before[0].shape  # pełna rozdzielczość zachowana
    for index in (6, 10, 15):  # w oknie maski
        assert _region_diff(before[index], after[index], inside=True) > 8
    for index in (0, 2, 25):  # poza oknem: tylko szum kodeka
        assert _region_diff(before[index], after[index], inside=True) < 4
    assert _region_diff(before[10], after[10], inside=False) < 4  # poza maską klatki bez zmian


@pytest.mark.slow
def test_rejected_detection_is_not_masked(clip: Path, tmp_path: Path) -> None:
    settings = settings_from_dict({})
    detections = detect_video(str(clip), [_FakeDetector("face", 500, 1500)], settings)
    rejected = [Detection(**{**d.__dict__, "status": "rejected"}) for d in detections]
    output = tmp_path / "unmasked.mp4"
    assert mask_video(str(clip), str(output), rejected, settings) == 0
    before, after = _read(clip), _read(output)
    assert _region_diff(before[10], after[10], inside=True) < 4


@pytest.mark.slow
def test_process_video_in_pipeline(
    clip: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fakes = {"face": _FakeDetector("face", 500, 1500), "plate": _FakeDetector("plate", 9999, 9999)}
    monkeypatch.setattr(video, "build_detectors", lambda *args, **kwargs: fakes)
    video.register()
    profile = ProfileConfig(
        device="cpu",
        face_model="placeholder-face-cpu",
        text_model="placeholder-text-cpu",
        asr_model="placeholder-asr-cpu",
        max_detection_resolution=720,
        data_dir=tmp_path,
        samples_dir=tmp_path / "samples",
        output_dir=tmp_path / "output",
        mappings_dir=tmp_path / "mappings",
    )
    result = run_pipeline(clip, JobConfig(scope=("face",)), profile)
    assert [d.type for d in result.detections] == ["face"]
    assert result.output_path.is_file()
    before, after = _read(clip), _read(result.output_path)
    assert _region_diff(before[10], after[10], inside=True) > 8


@pytest.mark.slow
def test_process_video_without_face_or_txt_scope_only_reencodes(
    clip: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _boom(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        raise AssertionError("detektory nie powinny być budowane")

    monkeypatch.setattr(video, "build_detectors", _boom)
    output = tmp_path / "plain.mp4"
    assert process_video(str(clip), str(output), JobConfig(scope=("audio",))) == []
    assert output.is_file()
