"""Walidacja pliku wejściowego przez ffprobe (CONTRACTS.md sekcja 8)."""

from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from core.errors import ValidationError

MAX_DURATION_S = 30 * 60
MIN_SHORT_SIDE = 720
MAX_SHORT_SIDE = 2160
MAX_LONG_SIDE = 3840

_VIDEO_CONTAINERS = frozenset({"mp4", "mov"})
_ISO_FORMATS = frozenset({"mov", "mp4"})
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_FILE_NOT_FOUND = "Nie znaleziono pliku."
_FORMAT = "Nieobsługiwany format pliku. Dozwolone formaty: MP4, MOV i MP3."
_CODEC = "Nieobsługiwany kodek wideo. Dozwolone kodeki: H.264 i H.265."
_NO_VIDEO = "Plik wideo nie zawiera ścieżki obrazu."
_DURATION = "Materiał jest dłuższy niż 30 minut."
_RESOLUTION = "Rozdzielczość jest poza zakresem 720p–4K."
_PROBE = "Nie udało się odczytać właściwości pliku."
_FFPROBE = "Nie znaleziono programu ffprobe. Zainstaluj FFmpeg i dodaj go do PATH."
_DURATION_MISSING = "Plik nie zawiera poprawnej długości."
_SIZE_MISSING = "Plik wideo nie zawiera rozdzielczości."


@dataclass(frozen=True)
class MediaInfo:
    """Plik, który przeszedł walidację."""

    path: Path
    container: Literal["mp4", "mov", "mp3"]
    duration_s: float
    video_codec: Literal["h264", "hevc"] | None
    width: int | None
    height: int | None


def validate_media(path: str | Path) -> MediaInfo:
    """Sprawdza format, kodek, długość i rozdzielczość. Przy błędzie rzuca ValidationError.

    Kontener (MP4, MOV, MP3) wynika z rozszerzenia i musi zgadzać się z ffprobe.
    Wideo ma być w H.264 albo H.265, trwać co najwyżej 30 minut i mieścić się w 720p–4K:
    krótszy bok od 720 do 2160 px, dłuższy bok do 3840 px, pion albo poziom.
    MP3 sprawdza tylko kontener i długość.
    """
    media_path = Path(path)
    if not media_path.is_file():
        raise ValidationError("file_not_found", _FILE_NOT_FOUND)

    container = _container(media_path)
    probed = _ffprobe(media_path)
    _ensure_container(container, probed)

    codec: Literal["h264", "hevc"] | None = None
    width: int | None = None
    height: int | None = None
    if container in _VIDEO_CONTAINERS:
        codec, width, height = _require_video(probed)

    duration = _duration_seconds(probed)
    if duration > MAX_DURATION_S:
        raise ValidationError("duration_too_long", _DURATION)
    if width is not None and height is not None and not _resolution_ok(width, height):
        raise ValidationError("resolution_out_of_range", _RESOLUTION)

    return MediaInfo(
        path=media_path,
        container=container,
        duration_s=duration,
        video_codec=codec,
        width=width,
        height=height,
    )


def _container(path: Path) -> Literal["mp4", "mov", "mp3"]:
    suffix = path.suffix.lower()
    if suffix == ".mp4":
        return "mp4"
    if suffix == ".mov":
        return "mov"
    if suffix == ".mp3":
        return "mp3"
    raise ValidationError("format_unsupported", _FORMAT)


def _ffprobe(path: Path) -> dict[str, Any]:
    executable = shutil.which("ffprobe")
    if executable is None:
        raise ValidationError("ffprobe_missing", _FFPROBE)
    command = [
        executable,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    flags = _NO_WINDOW if sys.platform == "win32" else 0
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=30,
            creationflags=flags,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValidationError("probe_failed", _PROBE) from exc
    except OSError as exc:
        raise ValidationError("probe_failed", _PROBE) from exc
    if completed.returncode != 0:
        raise ValidationError("probe_failed", _PROBE)
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise ValidationError("probe_failed", _PROBE) from exc
    if not isinstance(data, dict):
        raise ValidationError("probe_failed", _PROBE)
    return data


def _format_names(data: dict[str, Any]) -> set[str]:
    fmt = data.get("format")
    if not isinstance(fmt, dict):
        return set()
    raw = fmt.get("format_name")
    if not isinstance(raw, str):
        return set()
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


def _ensure_container(container: Literal["mp4", "mov", "mp3"], data: dict[str, Any]) -> None:
    names = _format_names(data)
    if container == "mp3":
        recognized = "mp3" in names
    else:
        recognized = not names.isdisjoint(_ISO_FORMATS)
    if not recognized:
        raise ValidationError("format_unsupported", _FORMAT)


def _primary_video_stream(data: dict[str, Any]) -> dict[str, Any] | None:
    streams = data.get("streams")
    if not isinstance(streams, list):
        return None
    for stream in streams:
        if not isinstance(stream, dict) or stream.get("codec_type") != "video":
            continue
        disposition = stream.get("disposition")
        if isinstance(disposition, dict) and disposition.get("attached_pic") == 1:
            continue
        return stream
    return None


def _require_video(
    data: dict[str, Any],
) -> tuple[Literal["h264", "hevc"], int, int]:
    stream = _primary_video_stream(data)
    if stream is None:
        raise ValidationError("codec_unsupported", _NO_VIDEO)
    raw_codec = stream.get("codec_name")
    if not isinstance(raw_codec, str):
        raise ValidationError("codec_unsupported", _CODEC)
    normalized = raw_codec.lower()
    if normalized == "h264":
        codec: Literal["h264", "hevc"] = "h264"
    elif normalized in {"hevc", "h265"}:
        codec = "hevc"
    else:
        raise ValidationError("codec_unsupported", _CODEC)
    width = _positive_int(stream.get("width"))
    height = _positive_int(stream.get("height"))
    if width is None or height is None:
        raise ValidationError("probe_failed", _SIZE_MISSING)
    return codec, width, height


def _positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return None
    return value


def _duration_seconds(data: dict[str, Any]) -> float:
    candidates: list[Any] = []
    fmt = data.get("format")
    if isinstance(fmt, dict):
        candidates.append(fmt.get("duration"))
    streams = data.get("streams")
    if isinstance(streams, list):
        for stream in streams:
            if isinstance(stream, dict):
                candidates.append(stream.get("duration"))
    for raw in candidates:
        parsed = _positive_float(raw)
        if parsed is not None:
            return parsed
    raise ValidationError("probe_failed", _DURATION_MISSING)


def _positive_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed) or parsed <= 0:
        return None
    return parsed


def _resolution_ok(width: int, height: int) -> bool:
    short, long = sorted((width, height))
    return MIN_SHORT_SIDE <= short <= MAX_SHORT_SIDE and long <= MAX_LONG_SIDE
