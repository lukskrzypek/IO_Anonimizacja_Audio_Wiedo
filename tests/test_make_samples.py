"""Generowanie krótkich próbek 720p i 1080p."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import make_samples
import pytest

from core.validation import validate_media


def _require_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("Brak ffmpeg albo ffprobe na PATH.")


def _video_size(path: Path) -> tuple[int, int, str]:
    completed = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,codec_name",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0
    payload = json.loads(completed.stdout)
    stream = payload["streams"][0]
    return int(stream["width"]), int(stream["height"]), str(stream["codec_name"])


def test_make_samples_writes_720p_and_1080p(tmp_path: Path) -> None:
    _require_ffmpeg()
    written = make_samples.make_samples(tmp_path, duration_s=0.2, fps=10)
    assert [path.name for path in written] == ["sample_720p.mp4", "sample_1080p.mp4"]
    assert _video_size(written[0]) == (1280, 720, "h264")
    assert _video_size(written[1]) == (1920, 1080, "h264")
    for path in written:
        info = validate_media(path)
        assert info.duration_s <= 30


def test_make_samples_rejects_long_duration(tmp_path: Path) -> None:
    with pytest.raises(make_samples.SampleError, match="30 sekund"):
        make_samples.make_samples(tmp_path, duration_s=31)


def test_make_samples_reports_missing_ffmpeg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(make_samples.shutil, "which", lambda _name: None)
    with pytest.raises(make_samples.SampleError, match="ffmpeg"):
        make_samples.make_samples(tmp_path, duration_s=0.2)
