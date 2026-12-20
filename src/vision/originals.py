"""Oryginalne wycinki obrazu spod masek (odzyskiwanie, A3.3) i ich nakładanie z powrotem.

``iter_original_patches`` robi jeden dodatkowy przebieg po pliku wejściowym. Dla każdej detekcji
wideo (poza ``rejected``) wycina ten sam obszar, który zasłoni ``mask_video`` (``pixel_region`` z
``mask_padding``), w tych samych klatkach (``start_ms <= t_ms <= end_ms``), i koduje go jako MKV
(H.264 crf 12 ``yuv444p`` albo bezstratne ``ffv1``). Długi ślad jest cięty na kawałki po
``restore_part_seconds``, żeby jeden blob w pamięci był mały (limit ``restore_max_blob_mb``).

Blob kawałka: ``ANP1`` + długość nagłówka (4 B, big-endian) + nagłówek JSON + bajty MKV.
Nagłówek niesie obszar i numer pierwszej klatki, więc blob jest samodzielny. Szyfrowanie robi
``security.save_mapping`` (core); ten moduł nie widzi kluczy.

``restore_patches`` czyta zamaskowany obraz, nakłada odszyfrowane kawałki i koduje wynik.
"""

from __future__ import annotations

import json
import logging
import os
import struct
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from core.config import DEFAULT_PROFILE, ENV_PROFILE
from core.errors import MediaError
from core.types import Detection
from vision.masking import MASKED_TYPES, pixel_region
from vision.settings import VisionSettings, load_vision_settings
from vision.video import (
    _frames,
    _probe_video,
    _start_encoder,
    _wanted_encoder,
    choose_encoder,
)

perf_logger = logging.getLogger("perf")

MAGIC = b"ANP1"
_NO_FFMPEG = "Nie znaleziono programu ffmpeg. Zainstaluj FFmpeg i dodaj go do PATH."
_PATCH_FAILED = "Nie udało się zapisać fragmentu obrazu do odzyskania. Zadanie przerwano."
_PATCH_TOO_BIG = "Fragment obrazu do odzyskania jest za duży. Zmniejsz restore_part_seconds."
_PATCH_BAD = "Fragment obrazu do odzyskania jest uszkodzony. Odzyskiwanie przerwano."
_RESTORE_FAILED = "Nie udało się odtworzyć obrazu. Plik wynikowy nie powstał."
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def pack_patch(header: dict[str, Any], payload: bytes) -> bytes:
    raw = json.dumps(header, separators=(",", ":")).encode("utf-8")
    return MAGIC + struct.pack(">I", len(raw)) + raw + payload


def unpack_patch(blob: bytes) -> tuple[dict[str, Any], bytes]:
    """Odwrotność ``pack_patch``. Błąd formatu to ``MediaError`` (po polsku)."""
    if len(blob) < 8 or blob[:4] != MAGIC:
        raise MediaError("patch_invalid", _PATCH_BAD)
    (size,) = struct.unpack(">I", blob[4:8])
    if size <= 0 or 8 + size > len(blob):
        raise MediaError("patch_invalid", _PATCH_BAD)
    try:
        header = json.loads(blob[8 : 8 + size])
    except ValueError as exc:
        raise MediaError("patch_invalid", _PATCH_BAD) from exc
    if not isinstance(header, dict):
        raise MediaError("patch_invalid", _PATCH_BAD)
    return header, blob[8 + size :]


@dataclass
class _Part:
    key: str
    region: tuple[int, int, int, int]
    first_frame: int
    path: Path
    process: subprocess.Popen[bytes]
    frames: int = 0


@dataclass
class _Track:
    det: Detection
    region: tuple[int, int, int, int]
    part_index: int = 0
    part: _Part | None = None
    done: list[str] = field(default_factory=list)


def _encoder_command(
    executable: str, width: int, height: int, fps: float, settings: VisionSettings, out: Path
) -> list[str]:
    if settings.restore_patch_codec == "ffv1":
        codec = ["-c:v", "ffv1", "-level", "3", "-pix_fmt", "bgr0"]
    else:
        codec = [
            "-c:v", "libx264", "-preset", "veryfast",
            "-crf", str(settings.restore_patch_crf), "-pix_fmt", "yuv444p",
        ]  # fmt: skip
    return [
        executable, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}", "-r", f"{fps:.6f}",
        "-i", "-", *codec, "-an", str(out),
    ]  # fmt: skip


def _open_part(
    executable: str,
    track: _Track,
    index: int,
    fps: float,
    settings: VisionSettings,
    workdir: Path,
) -> _Part:
    x0, y0, x1, y1 = track.region
    key = f"{track.det.id}.p{track.part_index:04d}"
    path = workdir / f"{key}.mkv"
    command = _encoder_command(executable, x1 - x0, y1 - y0, fps, settings, path)
    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=_NO_WINDOW,
        )
    except OSError as exc:
        raise MediaError("patch_encode_failed", _PATCH_FAILED) from exc
    return _Part(key, track.region, index, path, process)


def _close_part(part: _Part, fps: float, settings: VisionSettings) -> tuple[str, bytes]:
    process = part.process
    if process.stdin is not None:
        try:
            process.stdin.close()
        except OSError:
            pass
    code = process.wait()
    try:
        if code != 0 or not part.path.is_file():
            raise MediaError("patch_encode_failed", _PATCH_FAILED)
        payload = part.path.read_bytes()
    finally:
        part.path.unlink(missing_ok=True)
    header = {
        "v": 1,
        "region": list(part.region),
        "first_frame": part.first_frame,
        "frames": part.frames,
        "fps": round(fps, 6),
        "codec": settings.restore_patch_codec,
    }
    blob = pack_patch(header, payload)
    if len(blob) > settings.restore_max_blob_mb * 1024 * 1024:
        raise MediaError("patch_too_large", _PATCH_TOO_BIG)
    return part.key, blob


def iter_original_patches(
    input_path: str,
    detections: list[Detection],
    settings: VisionSettings | None = None,
    profile_name: str | None = None,
    workdir: Path | None = None,
) -> Iterator[tuple[str, bytes]]:
    """Kawałki ``(det_id.pNNNN, blob)`` w kolejności ich kończenia (po jednym w pamięci).

    Wołający zapisuje każdy blob od razu (``save_mapping``), zanim pobierze następny.
    """
    import shutil

    executable = shutil.which("ffmpeg")
    if executable is None:
        raise MediaError("ffmpeg_missing", _NO_FFMPEG)
    name = profile_name or os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    active_settings = settings if settings is not None else load_vision_settings(name)
    ordered = sorted(
        (
            d
            for d in detections
            if d.bbox is not None and d.type in MASKED_TYPES and d.status != "rejected"
        ),
        key=lambda d: d.start_ms,
    )
    if not ordered:
        return
    started = time.perf_counter()
    owned_tmp = tempfile.TemporaryDirectory(prefix="patches-", dir=workdir) if workdir else None
    if owned_tmp is None:
        owned_tmp = tempfile.TemporaryDirectory(prefix="patches-")
    out_dir = Path(owned_tmp.name)
    tracks: dict[str, _Track] = {}
    cursor = 0
    active: list[Detection] = []
    parts_total = 0
    try:
        part_frames = 1
        fps = 0.0
        for index, frame, fps in _frames(input_path):
            if index == 0:
                part_frames = max(1, round(fps * active_settings.restore_part_seconds))
            height, width = frame.shape[:2]
            t_ms = round(index * 1000 / fps)
            while cursor < len(ordered) and ordered[cursor].start_ms <= t_ms:
                active.append(ordered[cursor])
                cursor += 1
            finished_now = [d for d in active if d.end_ms < t_ms]
            active = [d for d in active if d.end_ms >= t_ms]
            for det in finished_now:
                track = tracks.get(det.id)
                if track is not None and track.part is not None:
                    parts_total += 1
                    yield _close_part(track.part, fps, active_settings)
                    track.part = None
            for det in active:
                assert det.bbox is not None
                track = tracks.get(det.id)
                if track is None:
                    region = pixel_region(det.bbox, width, height, active_settings.mask_padding)
                    if region is None:
                        continue
                    track = tracks[det.id] = _Track(det, region)
                if track.part is not None and track.part.frames >= part_frames:
                    parts_total += 1
                    yield _close_part(track.part, fps, active_settings)
                    track.part = None
                    track.part_index += 1
                if track.part is None:
                    track.part = _open_part(executable, track, index, fps, active_settings, out_dir)
                x0, y0, x1, y1 = track.region
                stdin = track.part.process.stdin
                assert stdin is not None
                try:
                    stdin.write(np.ascontiguousarray(frame[y0:y1, x0:x1]).tobytes())
                except (BrokenPipeError, OSError) as exc:
                    raise MediaError("patch_encode_failed", _PATCH_FAILED) from exc
                track.part.frames += 1
        for track in tracks.values():
            if track.part is not None:
                parts_total += 1
                yield _close_part(track.part, fps, active_settings)
                track.part = None
    finally:
        for track in tracks.values():
            if track.part is not None:
                track.part.process.kill()
                track.part.process.wait()
        owned_tmp.cleanup()
        perf_logger.info(
            "perf stage=extract_patches seconds=%.6f profile=%s parts=%d",
            time.perf_counter() - started,
            name,
            parts_total,
        )


def extract_original_patches(input_path: str, detections: list[Detection]) -> dict[str, bytes]:
    """Kontrakt sekcja 4 (v0.5): ``det_id.pNNNN`` -> blob kawałka. Cały wynik jest w pamięci;
    do długich materiałów użyj ``iter_original_patches``."""
    return dict(iter_original_patches(input_path, detections))


@dataclass
class _Playing:
    capture: Any
    region: tuple[int, int, int, int]
    last_frame: int


def restore_patches(
    masked_path: str,
    output_path: str,
    patch_dir: str,
    settings: VisionSettings | None = None,
    profile_name: str | None = None,
) -> int:
    """Nakłada kawałki z ``patch_dir`` (pliki ``*.anp`` = odszyfrowane bloby) na zamaskowany obraz.

    Zwraca liczbę nałożonych klatek wycinków. Pliki ``.anp`` i pomocnicze ``.mkv`` usuwa wołający
    razem z katalogiem. Wynik to obraz bez dźwięku, kodowany jak ``mask_video``.
    """
    import shutil

    import cv2

    executable = shutil.which("ffmpeg")
    if executable is None:
        raise MediaError("ffmpeg_missing", _NO_FFMPEG)
    name = profile_name or os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    active_settings = settings if settings is not None else load_vision_settings(name)
    directory = Path(patch_dir)
    plan: list[tuple[int, int, tuple[int, int, int, int], Path]] = []
    for blob_path in sorted(directory.glob("*.anp")):
        header, payload = unpack_patch(blob_path.read_bytes())
        try:
            region = tuple(int(v) for v in header["region"])
            first, count = int(header["first_frame"]), int(header["frames"])
        except (KeyError, TypeError, ValueError) as exc:
            raise MediaError("patch_invalid", _PATCH_BAD) from exc
        if len(region) != 4 or count < 1 or first < 0:
            raise MediaError("patch_invalid", _PATCH_BAD)
        media = blob_path.with_suffix(".mkv")
        media.write_bytes(payload)
        plan.append((first, count, (region[0], region[1], region[2], region[3]), media))
    plan.sort(key=lambda item: item[0])

    meta = _probe_video(masked_path)
    encoder = choose_encoder(executable, _wanted_encoder(active_settings, meta.codec))
    started = time.perf_counter()
    playing: list[_Playing] = []
    cursor = 0
    pasted = 0
    process: subprocess.Popen[bytes] | None = None
    try:
        for index, frame, fps in _frames(masked_path):
            height, width = frame.shape[:2]
            if process is None:
                process = _start_encoder(
                    executable, output_path, width, height, fps, active_settings, encoder
                )
            while cursor < len(plan) and plan[cursor][0] <= index:
                first, count, region, media = plan[cursor]
                capture = cv2.VideoCapture(str(media))
                if not capture.isOpened():
                    raise MediaError("patch_invalid", _PATCH_BAD)
                playing.append(_Playing(capture, region, first + count - 1))
                cursor += 1
            for item in playing:
                ok, patch = capture_read(item.capture)
                x0, y0, x1, y1 = item.region
                if not ok or patch.shape[:2] != (y1 - y0, x1 - x0) or y1 > height or x1 > width:
                    raise MediaError("patch_invalid", _PATCH_BAD)
                frame[y0:y1, x0:x1] = patch
                pasted += 1
            for item in [p for p in playing if p.last_frame <= index]:
                item.capture.release()
                playing.remove(item)
            assert process.stdin is not None
            try:
                process.stdin.write(np.ascontiguousarray(frame).tobytes())
            except (BrokenPipeError, OSError) as exc:
                raise MediaError("video_encode_failed", _RESTORE_FAILED) from exc
    finally:
        for item in playing:
            item.capture.release()
        if process is not None:
            if process.stdin is not None:
                try:
                    process.stdin.close()
                except OSError:
                    pass
            code = process.wait()
            if code != 0 and sys.exc_info()[0] is None:
                raise MediaError("video_encode_failed", _RESTORE_FAILED)
    if process is None:
        raise MediaError("video_open_failed", _RESTORE_FAILED)
    perf_logger.info(
        "perf stage=restore_video seconds=%.6f profile=%s patch_frames=%d",
        time.perf_counter() - started,
        name,
        pasted,
    )
    return pasted


def capture_read(capture: Any) -> tuple[bool, np.ndarray[Any, Any]]:
    ok, patch = capture.read()
    return bool(ok), np.asarray(patch)


def registry_extract(
    input_path: str, detections: list[Detection], workdir: Path | None = None
) -> Iterator[tuple[str, bytes]]:
    """Adapter pod `core.registry.VideoOriginals` (kolejność argumentów bez ustawień)."""
    return iter_original_patches(input_path, detections, workdir=workdir)


def registry_restore(masked_path: str, output_path: str, patch_dir: str) -> int:
    """Adapter pod `core.registry.VideoRestorer`."""
    return restore_patches(masked_path, output_path, patch_dir)
