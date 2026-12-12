"""H.265, obrót z displaymatrix, syntetyczne 4K i wybór kodera (CPU)."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytest.importorskip("cv2")

import cv2  # noqa: E402

from core.config import JobConfig  # noqa: E402
from core.types import Detection  # noqa: E402
from core.validation import validate_media  # noqa: E402
from vision import video  # noqa: E402
from vision.settings import settings_from_dict  # noqa: E402
from vision.video import choose_encoder, clear_encoder_cache, mask_video, process_video  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]


def _ffmpeg(*args: str) -> None:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("Brak ffmpeg albo ffprobe na PATH.")
    completed = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args],
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr.decode("utf-8", "replace"))


def _has_encoder(name: str) -> bool:
    if shutil.which("ffmpeg") is None:
        return False
    completed = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"],
        capture_output=True,
        check=False,
        timeout=30,
    )
    return completed.returncode == 0 and name.encode() in completed.stdout


def _read(path: Path) -> list[np.ndarray[Any, Any]]:
    capture = cv2.VideoCapture(str(path))
    capture.set(cv2.CAP_PROP_ORIENTATION_AUTO, 0)
    frames = []
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        frames.append(frame)
    capture.release()
    return frames


def _box(t_ms: int = 0) -> Detection:
    return Detection(
        id="det_v0001",
        type="face",
        start_ms=t_ms,
        end_ms=10_000,
        bbox=(0.0, 0.0, 1.0, 0.2),
        track_id=None,
        confidence=0.9,
        label=None,
        status="auto",
    )


@pytest.mark.slow
def test_hevc_input_stays_hevc(tmp_path: Path) -> None:
    if not _has_encoder("libx265"):
        pytest.skip("Build FFmpeg nie ma libx265.")
    source = tmp_path / "in.mp4"
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=1280x720:rate=10:duration=0.4",
        "-c:v",
        "libx265",
        "-preset",
        "veryfast",
        "-tag:v",
        "hvc1",
        "-pix_fmt",
        "yuv420p",
        str(source),
    )
    output = tmp_path / "out.mp4"
    clear_encoder_cache()
    assert process_video(str(source), str(output), JobConfig(scope=("txt",))) == []
    info = validate_media(output)
    assert info.video_codec == "hevc"
    assert info.width == 1280 and info.height == 720
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=codec_tag_string",
            "-of",
            "csv=p=0",
            str(output),
        ],
        capture_output=True,
        check=False,
    )
    assert b"hvc1" in probe.stdout


def _read_upright(path: Path) -> list[np.ndarray[Any, Any]]:
    capture = cv2.VideoCapture(str(path))
    capture.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
    frames = []
    while True:
        ok, frame = capture.read()
        if not ok:
            break
        frames.append(frame)
    capture.release()
    return frames


@pytest.mark.slow
def test_display_matrix_mask_lands_on_upright_frame(tmp_path: Path) -> None:
    """Lewa połowa czerwona, prawa to testsrc. Obrót 90° CCW przenosi wzór na górę kadru."""
    base = tmp_path / "base.mp4"
    rotated = tmp_path / "rotated.mp4"
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "color=c=red:s=640x720:r=10:d=0.3",
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=640x720:rate=10:duration=0.3",
        "-filter_complex",
        "hstack=inputs=2",
        "-frames:v",
        "3",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        str(base),
    )
    _ffmpeg("-display_rotation", "90", "-i", str(base), "-c", "copy", str(rotated))
    output = tmp_path / "masked.mp4"
    settings = settings_from_dict({})
    assert mask_video(str(rotated), str(output), [_box()], settings) == 3
    before, after = _read_upright(rotated), _read(output)
    assert after and after[0].shape == before[0].shape
    assert after[0].shape[0] > after[0].shape[1]
    height = after[0].shape[0]
    top = slice(0, int(0.15 * height))
    bottom = slice(int(0.55 * height), height)
    top_diff = np.abs(before[0][top].astype(int) - after[0][top].astype(int)).mean()
    bottom_diff = np.abs(before[0][bottom].astype(int) - after[0][bottom].astype(int)).mean()
    assert top_diff > 8
    assert bottom_diff < 8


@pytest.mark.slow
def test_synthetic_4k_logs_frame_time(caplog: pytest.LogCaptureFixture, tmp_path: Path) -> None:
    weights = ROOT / "models" / "face_detection_yunet_2023mar.onnx"
    if not weights.is_file():
        pytest.skip("brak wag YuNet (models/)")
    source = tmp_path / "uhd.mp4"
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=3840x2160:rate=12:duration=1",
        "-frames:v",
        "12",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        str(source),
    )
    output = tmp_path / "uhd_out.mp4"
    clear_encoder_cache()
    caplog.set_level(logging.INFO, logger="perf")
    process_video(str(source), str(output), JobConfig(scope=("face",)))
    assert output.is_file()
    info = validate_media(output)
    assert (info.width, info.height) == (3840, 2160)
    messages = [record.message for record in caplog.records if record.name == "perf"]
    detect = [message for message in messages if "stage=detect_video" in message]
    masked = [message for message in messages if "stage=mask_video" in message]
    assert detect and "ms_per_frame=" in detect[0]
    assert masked and "ms_per_frame=" in masked[0]


def test_nvenc_requires_a_successful_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_encoder_cache()

    def _run(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        if "-encoders" in command:
            listed = b" V....D h264_nvenc \n"
            return subprocess.CompletedProcess(command, 0, stdout=listed, stderr=b"")
        return subprocess.CompletedProcess(command, 1, stdout=b"", stderr=b"fail")

    monkeypatch.setattr(video.subprocess, "run", _run)
    assert choose_encoder("ffmpeg", "h264_nvenc") == "libx264"
    clear_encoder_cache()

    def _ok(command: list[str], **_kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        if "-encoders" in command:
            return subprocess.CompletedProcess(command, 0, stdout=b" h264_nvenc ", stderr=b"")
        return subprocess.CompletedProcess(command, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(video.subprocess, "run", _ok)
    assert choose_encoder("ffmpeg", "h264_nvenc") == "h264_nvenc"


def test_nvenc_choice_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("Brak ffmpeg na PATH.")
    clear_encoder_cache()
    caplog.set_level(logging.INFO, logger="vision.video")
    executable = shutil.which("ffmpeg")
    assert executable is not None
    chosen = choose_encoder(executable, "h264_nvenc")
    assert chosen in {"h264_nvenc", "libx264"}
    messages = [record.message for record in caplog.records if "encoder wanted=" in record.message]
    assert messages
    assert "nvenc=unverified_on_gpu" in messages[0]
    assert f"chosen={chosen}" in messages[0]
