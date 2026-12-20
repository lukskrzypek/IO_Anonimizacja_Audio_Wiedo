"""Rozdzielanie i składanie ścieżek przez FFmpeg (proces, bez wiązania biblioteki)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from core.errors import MediaError
from core.validation import MediaInfo

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_FFMPEG = "Nie znaleziono programu ffmpeg. Zainstaluj FFmpeg i dodaj go do PATH."
_FFPROBE = "Nie znaleziono programu ffprobe. Zainstaluj FFmpeg i dodaj go do PATH."
_FAILED = "Nie udało się przetworzyć pliku."
_EMPTY = "Plik nie zawiera ścieżki do złożenia."

Container = Literal["mp4", "mov", "mp3"]


def split_streams(info: MediaInfo, workdir: Path) -> tuple[Path | None, Path | None]:
    """Wyciąga obraz (kopia strumienia) i dźwięk (WAV PCM). Brak ścieżki daje None."""
    video: Path | None = None
    audio: Path | None = None
    if info.container in {"mp4", "mov"}:
        video = workdir / f"video.{info.container}"
        _ffmpeg(
            [
                "-i",
                str(info.path),
                "-map",
                "0:v:0",
                "-an",
                "-c",
                "copy",
                str(video),
            ]
        )
    if _has_audio(info.path):
        audio = workdir / "audio.wav"
        _ffmpeg(
            [
                "-i",
                str(info.path),
                "-map",
                "0:a:0",
                "-vn",
                "-c:a",
                "pcm_s16le",
                str(audio),
            ]
        )
    return video, audio


@dataclass(frozen=True)
class AudioParams:
    """Parametry ścieżki dźwiękowej oryginału (kodek, częstotliwość, kanały, bitrate)."""

    codec: str
    sample_rate: int | None
    channels: int | None
    bit_rate: int | None


# kodek oryginału -> koder FFmpeg; inne kodeki wracają do AAC (MP4/MOV) albo MP3 (plik .mp3)
_ENCODERS = {
    "aac": "aac",
    "mp3": "libmp3lame",
    "opus": "libopus",
    "ac3": "ac3",
    "pcm_s16le": "pcm_s16le",
    "pcm_s24le": "pcm_s24le",
    "pcm_s32le": "pcm_s32le",
}
_LOSSY = frozenset({"aac", "libmp3lame", "libopus", "ac3"})


def probe_audio(path: Path) -> AudioParams | None:
    """Parametry pierwszej ścieżki dźwiękowej pliku albo ``None``, gdy jej nie ma."""
    streams = _probe(path).get("streams")
    if not isinstance(streams, list):
        return None
    for item in streams:
        if isinstance(item, dict) and item.get("codec_type") == "audio":
            codec = item.get("codec_name")
            return AudioParams(
                codec=codec.lower() if isinstance(codec, str) else "",
                sample_rate=_positive_int(item.get("sample_rate")),
                channels=_positive_int(item.get("channels")),
                bit_rate=_positive_int(item.get("bit_rate")),
            )
    return None


def _positive_int(value: object) -> int | None:
    try:
        number = int(str(value))
    except ValueError:
        return None
    return number if number > 0 else None


def audio_encode_args(params: AudioParams | None, container: Container) -> list[str]:
    """Argumenty kodowania dźwięku zgodne z oryginałem (kodek, ``-ar``, ``-ac``, ``-b:a``).

    Bez parametrów (brak informacji) zostają domyślne: AAC w MP4/MOV, MP3 w pliku ``.mp3``.
    Kodek spoza ``_ENCODERS`` (np. wejście, którego nie umiemy zakodować w tym kontenerze)
    wraca do AAC albo MP3, ale częstotliwość i kanały zostają.
    """
    default = "libmp3lame" if container == "mp3" else "aac"
    encoder = default
    if params is not None and params.codec:
        wanted = _ENCODERS.get(params.codec, default)
        if container == "mp3":
            wanted = default  # plik .mp3 zawsze koduje MP3
        elif container == "mp4" and wanted.startswith("pcm_"):
            wanted = default  # PCM nie jest standardowym dźwiękiem w MP4
        encoder = wanted
    args = ["-c:a", encoder]
    if params is not None:
        if params.sample_rate:
            args += ["-ar", str(params.sample_rate)]
        if params.channels:
            args += ["-ac", str(params.channels)]
        same_family = encoder == _ENCODERS.get(params.codec) or container == "mp3"
        if params.bit_rate and encoder in _LOSSY and same_family:
            args += ["-b:a", str(params.bit_rate)]
    return args


def mux(
    video_path: Path | None,
    audio_path: Path | None,
    output_path: Path,
    *,
    container: Container,
    audio_params: AudioParams | None = None,
) -> None:
    """Składa plik wynikowy. Obraz jest kopiowany; dźwięk kodowany z parametrami oryginału.

    ``audio_params`` (z ``probe_audio`` na pliku wejściowym) zachowuje kodek, częstotliwość,
    kanały i bitrate; bez nich zostają domyślne AAC/MP3. Kodowanie obrazu robi moduł wideo.
    """
    if video_path is None and audio_path is None:
        raise MediaError("media_empty", _EMPTY)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    audio_args = audio_encode_args(audio_params, container)
    if container == "mp3":
        if audio_path is None:
            raise MediaError("media_empty", _EMPTY)
        _ffmpeg(["-i", str(audio_path), *audio_args, str(output_path)])
        return
    if video_path is None:
        raise MediaError("media_empty", _EMPTY)
    tag = _hevc_tag(video_path)
    if audio_path is None:
        _ffmpeg(["-i", str(video_path), "-c", "copy", *tag, str(output_path)])
        return
    _ffmpeg(
        [
            "-i",
            str(video_path),
            "-i",
            str(audio_path),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            *tag,
            *audio_args,
            str(output_path),
        ]
    )


def _hevc_tag(video_path: Path) -> list[str]:
    """``hvc1`` pozwala odtworzyć H.265 w MP4. Inny kodek nie dostaje znacznika."""
    if _video_codec(video_path) in {"hevc", "h265"}:
        return ["-tag:v", "hvc1"]
    return []


def _video_codec(path: Path) -> str | None:
    streams = _probe(path).get("streams")
    if not isinstance(streams, list):
        return None
    for item in streams:
        if isinstance(item, dict) and item.get("codec_type") == "video":
            codec = item.get("codec_name")
            return codec.lower() if isinstance(codec, str) else None
    return None


def _ffmpeg(args: list[str]) -> None:
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise MediaError("ffmpeg_missing", _FFMPEG)
    command = [executable, "-y", "-hide_banner", "-loglevel", "error", *args]
    _run(command)


def _has_audio(path: Path) -> bool:
    streams = _probe(path).get("streams")
    if not isinstance(streams, list):
        return False
    return any(isinstance(item, dict) and item.get("codec_type") == "audio" for item in streams)


def _probe(path: Path) -> dict[str, Any]:
    executable = shutil.which("ffprobe")
    if executable is None:
        raise MediaError("ffprobe_missing", _FFPROBE)
    command = [
        executable,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_streams",
        str(path),
    ]
    completed = _run(command)
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise MediaError("media_failed", _FAILED) from exc
    if not isinstance(data, dict):
        raise MediaError("media_failed", _FAILED)
    return data


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    flags = _NO_WINDOW if sys.platform == "win32" else 0
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=120,
            creationflags=flags,
        )
    except subprocess.TimeoutExpired as exc:
        raise MediaError("media_failed", _FAILED) from exc
    except OSError as exc:
        raise MediaError("media_failed", _FAILED) from exc
    if completed.returncode != 0:
        raise MediaError("media_failed", _FAILED)
    return completed
