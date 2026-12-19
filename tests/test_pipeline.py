"""Szkielet pipeline na krótkiej próbce generowanej przez ffmpeg."""

from __future__ import annotations

import logging
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from core.config import JobConfig, ProfileConfig
from core.errors import ValidationError
from core.pipeline import run_pipeline
from core.registry import (
    register_audio,
    register_video,
    set_plates_active,
    set_text_active,
    stub_process_audio,
    stub_process_video,
)
from core.types import Detection
from core.validation import validate_media

pytestmark = pytest.mark.slow  # 10 s, 720p: kodowanie klipu i ponowne składanie w wielu testach


def _require_ffmpeg() -> None:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("Brak ffmpeg albo ffprobe na PATH.")


def _ffmpeg(*args: str) -> None:
    completed = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args],
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", "replace")
        raise RuntimeError(detail or "ffmpeg zakończył się błędem")


def _profile(root: Path) -> ProfileConfig:
    return ProfileConfig(
        device="cpu",
        face_model="placeholder-face-cpu",
        text_model="placeholder-text-cpu",
        asr_model="placeholder-asr-cpu",
        max_detection_resolution=720,
        data_dir=root,
        samples_dir=root / "samples",
        output_dir=root / "output",
        mappings_dir=root / "mappings",
    )


@pytest.fixture(autouse=True)
def _registry_defaults() -> Iterator[None]:
    register_audio(stub_process_audio)
    register_video(stub_process_video)
    set_plates_active(lambda: False)
    set_text_active(lambda: False)
    yield
    register_audio(stub_process_audio)
    register_video(stub_process_video)
    set_plates_active(lambda: False)
    set_text_active(lambda: False)


@pytest.fixture(scope="module")
def clip(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    _require_ffmpeg()
    root = tmp_path_factory.mktemp("pipeline_media")
    video = root / "clip_10s.mp4"
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc=size=1280x720:rate=10:duration=10",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=10",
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
        str(video),
    )
    audio = root / "speech_10s.mp3"
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=10",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "32k",
        str(audio),
    )
    return {"mp4": video, "mp3": audio}


def _full_scope() -> JobConfig:
    return JobConfig(scope=("face", "txt", "audio"))


def test_detection_roundtrip() -> None:
    raw = {
        "id": "det_0001",
        "type": "face",
        "start_ms": 12000,
        "end_ms": 15400,
        "bbox": [0.31, 0.22, 0.08, 0.12],
        "track_id": 3,
        "confidence": 0.94,
        "label": None,
        "status": "auto",
    }
    detection = Detection.from_dict(raw)
    assert detection.to_dict() == raw


def test_pipeline_mp4_end_to_end(clip: dict[str, Path], tmp_path: Path) -> None:
    result = run_pipeline(clip["mp4"], _full_scope(), _profile(tmp_path))
    assert result.output_path == tmp_path / "output" / "clip_10s_anonymized.mp4"
    assert result.output_path.is_file()
    info = validate_media(result.output_path)
    assert info.container == "mp4"
    assert info.video_codec == "h264"
    assert info.duration_s == pytest.approx(10, abs=0.5)
    assert result.detections == ()
    assert set(result.timings) == {"validate", "split", "video", "audio", "mux"}


def test_audio_scope_skips_video(clip: dict[str, Path], tmp_path: Path) -> None:
    result = run_pipeline(
        clip["mp4"],
        JobConfig(scope=("audio",)),
        _profile(tmp_path),
    )
    assert "video" not in result.timings
    assert "audio" in result.timings
    info = validate_media(result.output_path)
    assert info.video_codec == "h264"
    assert info.duration_s == pytest.approx(10, abs=0.5)


def test_mp3_has_no_video_stage(clip: dict[str, Path], tmp_path: Path) -> None:
    result = run_pipeline(
        clip["mp3"],
        JobConfig(scope=("audio",)),
        _profile(tmp_path),
    )
    assert result.output_path.suffix == ".mp3"
    assert "video" not in result.timings
    info = validate_media(result.output_path)
    assert info.container == "mp3"
    assert info.duration_s == pytest.approx(10, abs=0.5)
    assert result.detections == ()


def test_registered_audio_detection_is_returned(clip: dict[str, Path], tmp_path: Path) -> None:
    found = Detection(
        id="det_audio_1",
        type="speech_pii",
        start_ms=1500,
        end_ms=2200,
        bbox=None,
        track_id=None,
        confidence=0.8,
        label="phone",
        status="auto",
    )

    def process_audio(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
        del config
        shutil.copyfile(input_path, output_path)
        return [found]

    register_audio(process_audio)
    result = run_pipeline(clip["mp4"], _full_scope(), _profile(tmp_path))
    assert result.detections == (found,)


def test_invalid_file_is_rejected_and_temp_is_removed(tmp_path: Path) -> None:
    rejected = tmp_path / "notatka.txt"
    rejected.write_text("to nie jest nagranie", encoding="utf-8")
    profile = _profile(tmp_path / "work")
    with pytest.raises(ValidationError) as caught:
        run_pipeline(rejected, JobConfig(scope=("face",)), profile)
    assert caught.value.code == "format_unsupported"
    assert "MP4" in caught.value.message_pl
    assert list(profile.data_dir.glob("job-*")) == []
    assert not profile.output_dir.exists()


_SCOPES = [
    ("face",),
    ("txt",),
    ("audio",),
    ("face", "txt"),
    ("face", "audio"),
    ("txt", "audio"),
    ("face", "txt", "audio"),
]


def _copy_media(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
    del config
    shutil.copyfile(input_path, output_path)
    return []


def _expected_warnings(
    scope: tuple[str, ...],
    *,
    video_real: bool,
    plates_real: bool,
    audio_real: bool,
) -> list[str]:
    selected = set(scope)
    found: list[str] = []
    if selected & {"face", "txt"} and not video_real:
        found.append("video_stub")
    if "face" in selected and (not video_real or not plates_real):
        found.append("plates_inactive")
    if "audio" in selected and not audio_real:
        found.append("audio_stub")
    if "txt" in selected:
        found.append("txt_inactive")
    return found


@pytest.mark.parametrize("scope", _SCOPES)
@pytest.mark.parametrize(
    ("video_real", "plates_real", "audio_real"),
    [
        (False, False, False),
        (True, False, False),
        (True, True, False),
        (False, False, True),
        (True, True, True),
    ],
)
def test_warnings_cover_every_scope_and_stub(
    clip: dict[str, Path],
    tmp_path: Path,
    scope: tuple[str, ...],
    video_real: bool,
    plates_real: bool,
    audio_real: bool,
) -> None:
    if video_real:
        register_video(_copy_media)
    if audio_real:
        register_audio(_copy_media)
    set_plates_active(lambda: plates_real)
    set_text_active(lambda: False)
    result = run_pipeline(clip["mp4"], JobConfig(scope=scope), _profile(tmp_path))
    expected = _expected_warnings(
        scope, video_real=video_real, plates_real=plates_real, audio_real=audio_real
    )
    assert result.warnings == expected
    # Pełny zestaw bez ``txt`` (wideo, tablice i audio naprawdę) nie może wyglądać na atrapę.
    if video_real and plates_real and audio_real and "txt" not in scope:
        assert result.warnings == []


def test_warnings_follow_scope_even_without_a_picture(
    clip: dict[str, Path], tmp_path: Path
) -> None:
    result = run_pipeline(clip["mp3"], JobConfig(scope=("face", "txt")), _profile(tmp_path))
    assert result.warnings == ["video_stub", "plates_inactive", "txt_inactive"]
    assert "video" not in result.timings


def test_same_input_and_output_is_rejected(clip: dict[str, Path], tmp_path: Path) -> None:
    source = clip["mp4"]
    profile = _profile(tmp_path)
    with pytest.raises(ValidationError) as caught:
        run_pipeline(source, JobConfig(scope=("face",)), profile, output_path=source)
    assert caught.value.code == "output_same_as_input"
    assert "tym samym" in caught.value.message_pl
    alias = source.parent / "podkatalog" / ".." / source.name
    with pytest.raises(ValidationError) as again:
        run_pipeline(source, JobConfig(scope=("face",)), profile, output_path=alias)
    assert again.value.code == "output_same_as_input"
    assert list(profile.data_dir.glob("job-*")) == []


def test_perf_log_has_stages_without_paths(
    clip: dict[str, Path], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="perf")
    run_pipeline(clip["mp4"], _full_scope(), _profile(tmp_path))
    messages = [record.message for record in caplog.records if record.name == "perf"]
    assert any("stage=validate" in message for message in messages)
    assert any("stage=mux" in message for message in messages)
    assert all("clip_10s" not in message for message in messages)
    assert all(message.startswith("perf stage=") for message in messages)
