#!/usr/bin/env python3
"""Metadane nagrań prowadzącego: ffprobe, fps, rotacja, dekodowanie i validate_media.

    python scripts/probe_samples.py
    python scripts/probe_samples.py data/samples/video1.mp4 data/samples/video2.mp4

Zapisuje JSON do ``data/samples/public/debug/probe.json`` (poza repo). Na stdout tylko
parametry techniczne i kody walidacji. Tagi kontenera (tytuł, autor) nie są wypisywane
ani zapisywane.
"""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DEBUG = ROOT / "data" / "samples" / "public" / "debug"
DEFAULT_INPUTS = (
    ROOT / "data" / "samples" / "video1.mp4",
    ROOT / "data" / "samples" / "video2.mp4",
)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# Względna różnica mediany odstępu PTS od 1/r_frame_rate, powyżej której fps uznajemy za zmienny.
_VFR_REL_TOL = 0.08
_MAX_PACKETS = 400


def _run(command: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=timeout,
        creationflags=_NO_WINDOW,
    )


def _ffprobe_json(path: Path) -> dict[str, Any]:
    exe = shutil.which("ffprobe")
    if exe is None:
        raise SystemExit("Brak ffprobe na PATH.")
    completed = _run(
        [exe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        timeout=60,
    )
    if completed.returncode != 0:
        raise SystemExit(f"ffprobe nie odczytał pliku {path.name}.")
    data = json.loads(completed.stdout)
    if not isinstance(data, dict):
        raise SystemExit(f"ffprobe zwrócił niepoprawny JSON dla {path.name}.")
    return data


def _parse_rate(raw: object) -> float | None:
    if not isinstance(raw, str) or "/" not in raw:
        return None
    num_s, den_s = raw.split("/", 1)
    try:
        num, den = float(num_s), float(den_s)
    except ValueError:
        return None
    if den == 0:
        return None
    value = num / den
    return value if value > 0 else None


def _rotation(stream: dict[str, Any]) -> int | None:
    tags = stream.get("tags")
    if isinstance(tags, dict) and "rotate" in tags:
        try:
            return int(str(tags["rotate"])) % 360
        except ValueError:
            return None
    side = stream.get("side_data_list")
    if isinstance(side, list):
        for item in side:
            if isinstance(item, dict) and "rotation" in item:
                try:
                    return int(item["rotation"]) % 360
                except (TypeError, ValueError):
                    return None
    return None


def _packet_pts(path: Path) -> list[float]:
    exe = shutil.which("ffprobe")
    if exe is None:
        return []
    completed = _run(
        [
            exe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "packet=pts_time",
            "-of",
            "csv=p=0",
            "-read_intervals",
            f"%+#{_MAX_PACKETS}",
            str(path),
        ],
        timeout=60,
    )
    values: list[float] = []
    for line in completed.stdout.splitlines():
        text = line.strip().rstrip(",")
        if not text or text == "N/A":
            continue
        try:
            values.append(float(text))
        except ValueError:
            continue
    values.sort()
    return values


def _fps_mode(r_fps: float | None, avg_fps: float | None, pts: list[float]) -> dict[str, Any]:
    deltas = [b - a for a, b in zip(pts, pts[1:], strict=False) if b > a]
    median_delta = statistics.median(deltas) if deltas else None
    expected = (1.0 / r_fps) if r_fps else None
    variable = False
    if r_fps and avg_fps and abs(r_fps - avg_fps) / r_fps > 0.01:
        variable = True
    if median_delta and expected and abs(median_delta - expected) / expected > _VFR_REL_TOL:
        variable = True
    # One missing packet is not VFR; count the share of deltas far from the median.
    if median_delta and deltas:
        odd = sum(1 for delta in deltas if abs(delta - median_delta) / median_delta > _VFR_REL_TOL)
        if odd / len(deltas) > 0.05:
            variable = True
    return {
        "r_fps": None if r_fps is None else round(r_fps, 4),
        "avg_fps": None if avg_fps is None else round(avg_fps, 4),
        "packets_sampled": len(pts),
        "median_pts_delta_s": None if median_delta is None else round(median_delta, 6),
        "fps_mode": "variable" if variable else "constant",
    }


def _decode_check(path: Path) -> dict[str, Any]:
    exe = shutil.which("ffmpeg")
    if exe is None:
        return {"ok": False, "errors": 1, "note": "brak ffmpeg"}
    started = time.perf_counter()
    completed = _run(
        [exe, "-v", "error", "-i", str(path), "-map", "0:v:0", "-f", "null", "-"],
        timeout=300,
    )
    elapsed = time.perf_counter() - started
    err_lines = [line for line in completed.stderr.splitlines() if line.strip()]
    # Bez treści klatek: tylko liczba linii błędu dekodera i kod wyjścia.
    return {
        "ok": completed.returncode == 0 and not err_lines,
        "exit_code": completed.returncode,
        "error_lines": len(err_lines),
        "seconds": round(elapsed, 2),
    }


def _stream(data: dict[str, Any], kind: str) -> dict[str, Any] | None:
    streams = data.get("streams")
    if not isinstance(streams, list):
        return None
    for item in streams:
        if isinstance(item, dict) and item.get("codec_type") == kind:
            if kind == "video":
                disposition = item.get("disposition")
                if isinstance(disposition, dict) and disposition.get("attached_pic") == 1:
                    continue
            return item
    return None


def probe_one(path: Path) -> dict[str, Any]:
    from core.errors import ValidationError
    from core.validation import validate_media

    data = _ffprobe_json(path)
    fmt = data.get("format") if isinstance(data.get("format"), dict) else {}
    video = _stream(data, "video") or {}
    audio = _stream(data, "audio") or {}
    r_fps = _parse_rate(video.get("r_frame_rate"))
    avg_fps = _parse_rate(video.get("avg_frame_rate"))
    pts = _packet_pts(path)
    fps_info = _fps_mode(r_fps, avg_fps, pts)
    video_dur = _as_float(video.get("duration"))
    audio_dur = _as_float(audio.get("duration"))
    format_dur = _as_float(fmt.get("duration") if isinstance(fmt, dict) else None)
    validation: dict[str, Any]
    try:
        info = validate_media(path)
        validation = {
            "ok": True,
            "container": info.container,
            "video_codec": info.video_codec,
            "width": info.width,
            "height": info.height,
            "duration_s": round(info.duration_s, 3),
        }
    except ValidationError as exc:
        validation = {"ok": False, "code": exc.code}

    unusual: list[str] = []
    if fps_info["fps_mode"] == "variable":
        unusual.append("variable_fps")
    rotation = _rotation(video)
    if rotation not in (None, 0):
        unusual.append(f"rotation_{rotation}")
    width = video.get("width")
    height = video.get("height")
    if isinstance(width, int) and isinstance(height, int) and min(width, height) < 720:
        unusual.append("short_side_below_720")
    if video_dur and audio_dur and abs(video_dur - audio_dur) > 1.0:
        unusual.append("av_duration_mismatch")
    decode = _decode_check(path)
    if not decode.get("ok"):
        unusual.append("video_decode_errors")

    return {
        "file": path.name,
        "size_bytes": path.stat().st_size,
        "container_format": fmt.get("format_name") if isinstance(fmt, dict) else None,
        "format_duration_s": None if format_dur is None else round(format_dur, 3),
        "format_bitrate": _as_int(fmt.get("bit_rate") if isinstance(fmt, dict) else None),
        "video": {
            "codec": video.get("codec_name"),
            "profile": video.get("profile"),
            "width": width,
            "height": height,
            "pix_fmt": video.get("pix_fmt"),
            "duration_s": None if video_dur is None else round(video_dur, 3),
            "bitrate": _as_int(video.get("bit_rate")),
            "rotation": rotation if rotation is not None else 0,
            **fps_info,
        },
        "audio": {
            "codec": audio.get("codec_name"),
            "profile": audio.get("profile"),
            "sample_rate": _as_int(audio.get("sample_rate")),
            "channels": audio.get("channels"),
            "channel_layout": audio.get("channel_layout"),
            "duration_s": None if audio_dur is None else round(audio_dur, 3),
            "bitrate": _as_int(audio.get("bit_rate")),
        },
        "decode": decode,
        "validate_media": validation,
        "unusual": unusual,
    }


def _as_float(value: object) -> float | None:
    try:
        parsed = float(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _as_int(value: object) -> int | None:
    try:
        parsed = int(str(value))
    except (TypeError, ValueError):
        return None
    return parsed


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="*", type=Path, default=list(DEFAULT_INPUTS))
    parser.add_argument("--out", type=Path, default=DEBUG / "probe.json")
    args = parser.parse_args()
    records = []
    for path in args.inputs:
        if not path.is_file():
            raise SystemExit(f"Brak pliku: {path.name}")
        records.append(probe_one(path))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps(records, ensure_ascii=False, indent=2))
    print(f"Zapisano {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
