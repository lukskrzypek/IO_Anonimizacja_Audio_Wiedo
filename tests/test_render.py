"""Render: maski na oryginale wg aktualnych detekcji (szybki klip syntetyczny)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from audio.pipeline import apply_detections, extract_original_segments
from core.config import JobConfig
from core.registry import (
    register_audio,
    register_audio_masker,
    register_audio_originals,
    register_video,
    register_video_masker,
    register_video_originals,
    stub_process_audio,
    stub_process_video,
)
from core.render import render_job
from core.restore import save_detection_mappings
from core.types import Detection
from vision.originals import registry_extract, registry_restore
from vision.video import mask_video_registered

pytestmark = pytest.mark.skipif(
    shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
    reason="brak ffmpeg/ffprobe w PATH",
)

JOB = "job_aabbccddeeff"
FACE = Detection("det_v0001", "face", 0, 400, (0.10, 0.10, 0.30, 0.30), None, 0.9, None, "auto")
MANUAL = Detection("det_m0001", "face", 0, 400, (0.55, 0.55, 0.25, 0.25), None, 1.0, None, "manual")
SPEECH = Detection("det_a0001", "speech_pii", 100, 300, None, None, 0.8, "phone", "auto")


def _ffmpeg(*args: str) -> None:
    subprocess.run(  # noqa: S603
        ["ffmpeg", "-v", "error", "-y", *args],
        check=True,
        timeout=60,
    )


@pytest.fixture
def clip(tmp_path: Path) -> Path:
    path = tmp_path / "klip.mp4"
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=1280x720:rate=10:duration=0.5",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=0.5:sample_rate=16000",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-shortest",
        str(path),
    )
    return path


@pytest.fixture(autouse=True)
def _wire() -> None:
    register_video(stub_process_video)
    register_video_masker(mask_video_registered)
    register_video_originals(registry_extract, registry_restore)
    register_audio(stub_process_audio)
    register_audio_masker(apply_detections)
    register_audio_originals(extract_original_segments)
    yield
    register_video(stub_process_video)
    register_audio(stub_process_audio)


def _frame(path: Path) -> np.ndarray:
    import cv2

    capture = cv2.VideoCapture(str(path))
    ok, frame = capture.read()
    capture.release()
    assert ok
    return frame


def _region_mae(a: np.ndarray, b: np.ndarray, bbox: tuple[float, float, float, float]) -> float:
    height, width = a.shape[:2]
    x, y, w, h = bbox
    x0, y0 = int(x * width), int(y * height)
    x1, y1 = int((x + w) * width), int((y + h) * height)
    return float(
        np.mean(np.abs(a[y0:y1, x0:x1].astype(np.int16) - b[y0:y1, x0:x1].astype(np.int16)))
    )


def test_registry_maskers_reset_with_stub() -> None:
    from core.registry import get_audio_masker, get_video_masker

    assert get_video_masker() is not None
    register_video(stub_process_video)
    assert get_video_masker() is None
    register_video_masker(mask_video_registered)
    register_audio(stub_process_audio)
    assert get_audio_masker() is None


def test_reject_restores_region_and_manual_covers_it(
    clip: Path, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("ANON_DATA_DIR", str(tmp_path / "dane"))
    import security

    security.configure(tmp_path / "sec", "haslo-glowne-testowe")
    try:
        original = _frame(clip)
        out = tmp_path / "out.mp4"
        profile_dir = tmp_path / "work"
        profile_dir.mkdir()
        from dataclasses import replace

        from core.config import load_profile

        profile = replace(load_profile(), data_dir=profile_dir)
        config = JobConfig(scope=("face", "audio"))
        render_job(JOB, clip, out, [FACE], config, profile)
        masked = _frame(out)
        assert _region_mae(original, masked, FACE.bbox or (0, 0, 1, 1)) > 8.0

        rejected = Detection(
            FACE.id, FACE.type, FACE.start_ms, FACE.end_ms, FACE.bbox, None, 0.9, None, "rejected"
        )
        render_job(JOB, clip, out, [rejected], config, profile)
        restored = _frame(out)
        assert _region_mae(original, restored, FACE.bbox or (0, 0, 1, 1)) < 12.0

        render_job(JOB, clip, out, [rejected, MANUAL], config, profile)
        covered = _frame(out)
        assert _region_mae(original, covered, MANUAL.bbox or (0, 0, 1, 1)) > 8.0
        assert _region_mae(original, covered, FACE.bbox or (0, 0, 1, 1)) < 12.0
    finally:
        security.reset()


def test_save_detection_mappings_writes_video_keys(clip: Path, tmp_path: Path) -> None:
    import security
    from security.errors import NotFoundError

    security.configure(tmp_path / "sec", "haslo-glowne-testowe")
    try:
        summary = save_detection_mappings(JOB, clip, [MANUAL])
        assert summary.video_parts >= 1
        security.load_mapping(JOB, "det_m0001.p0000")
        with pytest.raises(NotFoundError):
            security.load_mapping(JOB, "_manifest")
    finally:
        security.reset()


def test_render_rejected_audio_keeps_samples(clip: Path, tmp_path: Path) -> None:
    import wave

    import security
    from core.media import split_streams
    from core.validation import validate_media

    security.configure(tmp_path / "sec", "haslo-glowne-testowe")
    try:
        from dataclasses import replace

        from core.config import load_profile

        profile = replace(load_profile(), data_dir=tmp_path / "work")
        (tmp_path / "work").mkdir()
        out = tmp_path / "audio_out.mp4"
        config = JobConfig(scope=("audio",))
        muted = Detection(
            SPEECH.id,
            SPEECH.type,
            SPEECH.start_ms,
            SPEECH.end_ms,
            None,
            None,
            0.8,
            "phone",
            "auto",
        )
        render_job(JOB, clip, out, [muted], config, profile)
        info = validate_media(out)
        _video, audio = split_streams(info, tmp_path)
        assert audio is not None
        with wave.open(str(audio), "rb") as reader:
            rate = reader.getframerate()
            samples = np.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2")
        start = int(SPEECH.start_ms * rate / 1000)
        end = int(SPEECH.end_ms * rate / 1000)
        assert int(np.max(np.abs(samples[start:end]))) < 500

        rejected = Detection(
            SPEECH.id,
            SPEECH.type,
            SPEECH.start_ms,
            SPEECH.end_ms,
            None,
            None,
            0.8,
            "phone",
            "rejected",
        )
        render_job(JOB, clip, out, [rejected], config, profile)
        info = validate_media(out)
        work2 = tmp_path / "split2"
        work2.mkdir()
        _video, audio = split_streams(info, work2)
        assert audio is not None
        with wave.open(str(audio), "rb") as reader:
            samples = np.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2")
        assert int(np.max(np.abs(samples[start:end]))) > 500
    finally:
        security.reset()
