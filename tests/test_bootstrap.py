"""Rejestracja modułów przy starcie i punkt wejścia ``python -m core.pipeline``."""

from __future__ import annotations

import logging
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

import core.bootstrap as bootstrap
from core.bootstrap import register_all
from core.config import JobConfig
from core.pipeline import main
from core.registry import (
    is_audio_stub,
    is_video_stub,
    register_audio,
    register_video,
    set_plates_active,
    set_text_active,
    stub_process_audio,
    stub_process_video,
)
from core.types import Detection


def _copy(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
    del config
    from shutil import copyfile

    copyfile(input_path, output_path)
    return []


@pytest.fixture(autouse=True)
def _clean_registry() -> Iterator[None]:
    bootstrap._done = False
    register_audio(stub_process_audio)
    register_video(stub_process_video)
    set_plates_active(lambda: False)
    set_text_active(lambda: False)
    yield
    bootstrap._done = False
    register_audio(stub_process_audio)
    register_video(stub_process_video)
    set_plates_active(lambda: False)
    set_text_active(lambda: False)


def test_register_all_wires_real_modules_once_and_logs(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    import vision.video as video

    calls = {"n": 0}
    real = video.register

    def _counted() -> None:
        calls["n"] += 1
        real()

    monkeypatch.setattr(video, "register", _counted)
    with caplog.at_level(logging.INFO, logger="core.bootstrap"):
        first = register_all()
        second = register_all()
    assert calls["n"] == 1
    assert first == second
    assert first["video"] is True and first["audio"] is True
    assert not is_video_stub() and not is_audio_stub()
    messages = [record.message for record in caplog.records if record.name == "core.bootstrap"]
    assert any(message.startswith("modules video=real audio=real plates=") for message in messages)
    assert all("\\" not in message and "/" not in message for message in messages)


def test_register_all_keeps_stub_when_vision_fails(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    import vision.video as video

    def _broken() -> None:
        raise ImportError("cv2")

    monkeypatch.setattr(video, "register", _broken)
    with caplog.at_level(logging.WARNING, logger="core.bootstrap"):
        status = register_all()
    assert status["video"] is False
    assert is_video_stub()
    assert any("video stayed stub" in record.message for record in caplog.records)


def test_main_rejects_same_path(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "pusty.mp4"
    source.write_bytes(b"")
    code = main([str(source), str(source), "--scope", "face"])
    assert code == 1
    assert "tym samym" in capsys.readouterr().err


def test_main_reports_no_warnings_when_modules_are_real(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("Brak ffmpeg na PATH.")
    source = tmp_path / "in.mp4"
    completed = subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=1280x720:rate=10:duration=0.4",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=0.4",
            "-shortest",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "32k",
            str(source),
        ],
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr.decode("utf-8", "replace")

    def _ready() -> dict[str, bool]:
        register_video(_copy)
        register_audio(_copy)
        set_plates_active(lambda: True)
        return {"video": True, "audio": True}

    monkeypatch.setattr(bootstrap, "register_all", _ready)
    output = tmp_path / "wynik.mp4"
    code = main([str(source), str(output), "--scope", "face", "audio"])
    assert code == 0
    assert output.is_file()
    assert "ostrzezenia: brak" in capsys.readouterr().out
