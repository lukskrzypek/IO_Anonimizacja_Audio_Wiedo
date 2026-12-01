"""Walidacja materiału na krótkich plikach generowanych przez ffmpeg."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

import core.validation as validation
from core.errors import ValidationError
from core.validation import validate_media

_FORMAT = "Nieobsługiwany format pliku. Dozwolone formaty: MP4, MOV i MP3."
_CODEC = "Nieobsługiwany kodek wideo. Dozwolone kodeki: H.264 i H.265."
_NO_VIDEO = "Plik wideo nie zawiera ścieżki obrazu."
_DURATION = "Materiał jest dłuższy niż 30 minut."
_RESOLUTION = "Rozdzielczość jest poza zakresem 720p–4K."
_PROBE = "Nie udało się odczytać właściwości pliku."
_DURATION_MISSING = "Plik nie zawiera poprawnej długości."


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


def _video(path: Path, size: str, codec: str) -> None:
    args = [
        "-f",
        "lavfi",
        "-i",
        f"color=c=black:s={size}:r=10:d=0.2",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=mono:d=0.2",
        "-shortest",
        "-c:v",
        codec,
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "32k",
    ]
    if codec in {"libx264", "libx265"}:
        args.extend(["-preset", "ultrafast"])
    args.append(str(path))
    _ffmpeg(*args)


@pytest.fixture(scope="module")
def samples(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    _require_ffmpeg()
    root = tmp_path_factory.mktemp("media")
    made = {
        "mp4_720": (root / "clip_720.mp4", "1280x720", "libx264"),
        "mp4_4k": (root / "clip_4k.mp4", "3840x2160", "libx264"),
        "mp4_portrait": (root / "clip_portrait.mp4", "720x1280", "libx264"),
        "mp4_small": (root / "clip_small.mp4", "640x360", "libx264"),
        "mp4_wide": (root / "clip_wide.mp4", "3842x720", "libx264"),
        "mp4_mpeg4": (root / "clip_mpeg4.mp4", "1280x720", "mpeg4"),
        "mp4_hevc": (root / "clip_hevc.mp4", "1280x720", "libx265"),
        "mov_720": (root / "clip_720.mov", "1280x720", "libx264"),
    }
    paths: dict[str, Path] = {}
    for name, (path, size, codec) in made.items():
        _video(path, size, codec)
        paths[name] = path
    mp3 = root / "speech.mp3"
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=0.4",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "32k",
        str(mp3),
    )
    paths["mp3"] = mp3
    return paths


def _expect(path: Path, code: str, message: str) -> None:
    with pytest.raises(ValidationError) as caught:
        validate_media(path)
    assert caught.value.code == code
    assert caught.value.message_pl == message


def _probe_with_duration(path: Path, seconds: str | None) -> dict[str, Any]:
    payload: dict[str, Any] = json.loads(json.dumps(validation._ffprobe(path)))
    fmt = payload.get("format")
    assert isinstance(fmt, dict)
    if seconds is None:
        fmt.pop("duration", None)
        for stream in payload.get("streams", []):
            if isinstance(stream, dict):
                stream.pop("duration", None)
    else:
        fmt["duration"] = seconds
    return payload


def test_missing_file(tmp_path: Path) -> None:
    _expect(tmp_path / "brak.mp4", "file_not_found", "Nie znaleziono pliku.")


def test_directory_is_not_a_file(tmp_path: Path) -> None:
    _expect(tmp_path, "file_not_found", "Nie znaleziono pliku.")


def test_unsupported_extension(tmp_path: Path) -> None:
    path = tmp_path / "material.avi"
    path.write_bytes(b"nie-plik-wideo")
    _expect(path, "format_unsupported", _FORMAT)


def test_ffprobe_missing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    path = tmp_path / "clip.mp4"
    path.write_bytes(b"x")
    monkeypatch.setattr(validation.shutil, "which", lambda _name: None)
    _expect(
        path,
        "ffprobe_missing",
        "Nie znaleziono programu ffprobe. Zainstaluj FFmpeg i dodaj go do PATH.",
    )


def test_unreadable_file(tmp_path: Path) -> None:
    _require_ffmpeg()
    path = tmp_path / "pusty.mp4"
    path.write_bytes(b"")
    _expect(path, "probe_failed", _PROBE)


def test_mp4_h264_720p(samples: dict[str, Path]) -> None:
    info = validate_media(str(samples["mp4_720"]))
    assert info.path == samples["mp4_720"]
    assert info.container == "mp4"
    assert info.video_codec == "h264"
    assert (info.width, info.height) == (1280, 720)
    assert 0 < info.duration_s <= 1


def test_uppercase_suffix(samples: dict[str, Path], tmp_path: Path) -> None:
    target = tmp_path / "Material 720.MP4"
    shutil.copyfile(samples["mp4_720"], target)
    info = validate_media(target)
    assert info.container == "mp4"
    assert info.video_codec == "h264"


def test_mov_and_hevc_and_mp3(samples: dict[str, Path]) -> None:
    mov = validate_media(samples["mov_720"])
    assert mov.container == "mov"
    assert mov.video_codec == "h264"
    assert (mov.width, mov.height) == (1280, 720)

    hevc = validate_media(samples["mp4_hevc"])
    assert hevc.container == "mp4"
    assert hevc.video_codec == "hevc"

    audio = validate_media(samples["mp3"])
    assert audio.container == "mp3"
    assert audio.video_codec is None
    assert audio.width is None
    assert audio.height is None
    assert audio.duration_s > 0


def test_bounds_720p_and_4k(samples: dict[str, Path]) -> None:
    portrait = validate_media(samples["mp4_portrait"])
    assert (portrait.width, portrait.height) == (720, 1280)
    uhd = validate_media(samples["mp4_4k"])
    assert (uhd.width, uhd.height) == (3840, 2160)


@pytest.mark.parametrize("name", ["mp4_small", "mp4_wide"])
def test_resolution_out_of_range(samples: dict[str, Path], name: str) -> None:
    _expect(samples[name], "resolution_out_of_range", _RESOLUTION)


def test_mpeg4_codec_rejected(samples: dict[str, Path]) -> None:
    _expect(samples["mp4_mpeg4"], "codec_unsupported", _CODEC)


def test_mp3_bytes_with_mp4_suffix(samples: dict[str, Path], tmp_path: Path) -> None:
    target = tmp_path / "podmieniony.mp4"
    shutil.copyfile(samples["mp3"], target)
    _expect(target, "format_unsupported", _FORMAT)


def test_audio_only_mp4(samples: dict[str, Path], tmp_path: Path) -> None:
    target = tmp_path / "tylko_audio.mp4"
    _ffmpeg(
        "-i",
        str(samples["mp3"]),
        "-c:a",
        "aac",
        "-vn",
        str(target),
    )
    _expect(target, "codec_unsupported", _NO_VIDEO)


def test_duration_exactly_30_min(samples: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _probe_with_duration(samples["mp4_720"], "1800")
    monkeypatch.setattr(validation, "_ffprobe", lambda _path: payload)
    info = validate_media(samples["mp4_720"])
    assert info.duration_s == 1800


def test_duration_over_30_min(samples: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _probe_with_duration(samples["mp3"], "1800.001")
    monkeypatch.setattr(validation, "_ffprobe", lambda _path: payload)
    _expect(samples["mp3"], "duration_too_long", _DURATION)


def test_duration_taken_from_stream(
    samples: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    payload = _probe_with_duration(samples["mp4_720"], None)
    streams = payload.get("streams")
    assert isinstance(streams, list) and streams
    assert isinstance(streams[0], dict)
    streams[0]["duration"] = "1.25"
    monkeypatch.setattr(validation, "_ffprobe", lambda _path: payload)
    assert validate_media(samples["mp4_720"]).duration_s == 1.25


def test_duration_missing(samples: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _probe_with_duration(samples["mp4_720"], None)
    monkeypatch.setattr(validation, "_ffprobe", lambda _path: payload)
    _expect(samples["mp4_720"], "probe_failed", _DURATION_MISSING)
