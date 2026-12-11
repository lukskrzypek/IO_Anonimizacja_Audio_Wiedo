"""Moduł wideo: detekcja → segmenty ``Detection`` → maskowanie → plik (CONTRACTS.md sekcja 4).

``process_video`` działa dwuprzebiegowo: najpierw detekcja na (przeskalowanych) klatkach i scalanie
wykryć w odcinki, potem maskowanie pełnej rozdzielczości według gotowej listy. Dzięki temu redaktor
może zmienić listę (``status``/``bbox``) i wywołać ``mask_video`` jeszcze raz.

Zakres: ``face`` obejmuje twarze i tablice; ``txt`` (tekst w kadrze) jeszcze nie istnieje.
Odcinki bez śledzenia (tydzień 5): ramka odcinka to suma ramek z kolejnych klatek (maska większa,
ale bezpieczna), a ``hold_ms`` przedłuża maskę po chwilowej utracie detekcji.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from core.config import DEFAULT_PROFILE, ENV_PROFILE, JobConfig
from core.errors import MediaError
from core.registry import register_video
from core.types import Detection
from vision.detectors import Detector, build_detectors
from vision.masking import MaskSettings, apply_masks
from vision.settings import VisionSettings, load_vision_settings

perf_logger = logging.getLogger("perf")
logger = logging.getLogger(__name__)

_OPEN = "Nie udało się otworzyć nagrania wideo."
_FPS = "Nie udało się odczytać liczby klatek na sekundę."
_NO_FFMPEG = "Nie znaleziono programu ffmpeg. Zainstaluj FFmpeg i dodaj go do PATH."
_ENCODE = "Nie udało się zakodować obrazu."
_MAX_GROWTH = 2.0  # największy dopuszczalny wzrost ramki odcinka przy scalaniu


@dataclass
class _Segment:
    kind: str
    box: list[float]  # x1, y1, x2, y2 (znormalizowane), suma ramek członków
    start_ms: int
    last_seen_ms: int
    confidence: float


def _area(box: list[float]) -> float:
    return max(0.0, box[2] - box[0]) * max(0.0, box[3] - box[1])


def _iou(a: list[float], b: list[float]) -> float:
    inter_w = min(a[2], b[2]) - max(a[0], b[0])
    inter_h = min(a[3], b[3]) - max(a[1], b[1])
    if inter_w <= 0 or inter_h <= 0:
        return 0.0
    inter = inter_w * inter_h
    union = _area(a) + _area(b) - inter
    return inter / union if union > 0 else 0.0


def _xyxy(item: Detection) -> list[float]:
    assert item.bbox is not None
    x, y, w, h = item.bbox
    return [x, y, x + w, y + h]


class SegmentBuilder:
    """Scala wykrycia z kolejnych klatek w odcinki (jeden odcinek = jeden obiekt w czasie)."""

    def __init__(self, hold_ms: int, stride_ms: int, merge_iou: float) -> None:
        self._hold_ms = hold_ms
        self._tail_ms = max(hold_ms, stride_ms)
        self._merge_iou = merge_iou
        self._active: list[_Segment] = []
        self._done: list[_Segment] = []

    def add_frame(self, t_ms: int, found: list[Detection]) -> None:
        still: list[_Segment] = []
        for segment in self._active:
            if t_ms > segment.last_seen_ms + self._hold_ms:
                self._done.append(segment)
            else:
                still.append(segment)
        self._active = still
        candidates: list[tuple[float, int, int]] = []
        boxes = [_xyxy(item) for item in found if item.bbox is not None]
        items = [item for item in found if item.bbox is not None]
        for i, item in enumerate(items):
            for j, segment in enumerate(self._active):
                if segment.kind != item.type:
                    continue
                score = _iou(boxes[i], segment.box)
                union = _union(boxes[i], segment.box)
                bigger = max(_area(boxes[i]), _area(segment.box))
                if score >= self._merge_iou and _area(union) <= _MAX_GROWTH * bigger:
                    candidates.append((score, i, j))
        candidates.sort(reverse=True)
        used_items: set[int] = set()
        used_segments: set[int] = set()
        for _score, i, j in candidates:
            if i in used_items or j in used_segments:
                continue
            used_items.add(i)
            used_segments.add(j)
            segment = self._active[j]
            segment.box = _union(segment.box, boxes[i])
            segment.last_seen_ms = t_ms
            segment.confidence = max(segment.confidence, items[i].confidence)
        for i, item in enumerate(items):
            if i not in used_items:
                self._active.append(_Segment(item.type, boxes[i], t_ms, t_ms, item.confidence))

    def finish(self) -> list[Detection]:
        segments = sorted(self._done + self._active, key=lambda s: (s.start_ms, s.kind))
        self._done, self._active = [], []
        result: list[Detection] = []
        for number, segment in enumerate(segments, start=1):
            x1, y1, x2, y2 = (min(max(v, 0.0), 1.0) for v in segment.box)
            result.append(
                Detection(
                    id=f"det_{number:04d}",
                    type=segment.kind,
                    start_ms=segment.start_ms,
                    end_ms=segment.last_seen_ms + self._tail_ms,
                    bbox=(x1, y1, x2 - x1, y2 - y1),
                    track_id=None,
                    confidence=segment.confidence,
                    label=None,
                    status="auto",
                )
            )
        return result


def _union(a: list[float], b: list[float]) -> list[float]:
    return [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    fps: float


def _open_capture(path: str) -> Any:
    import cv2

    capture = cv2.VideoCapture(path)
    if not capture.isOpened():
        raise MediaError("video_open_failed", _OPEN)
    return capture


def _frames(path: str) -> Iterator[tuple[int, np.ndarray[Any, Any], float]]:
    """Kolejne klatki ``(indeks, BGR, fps)``; czas klatki to ``indeks * 1000 / fps``."""
    import cv2

    capture = _open_capture(path)
    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        if not fps > 0:
            raise MediaError("video_fps_invalid", _FPS)
        index = 0
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            yield index, frame, fps
            index += 1
    finally:
        capture.release()


def detect_video(
    input_path: str,
    detectors: list[Detector],
    settings: VisionSettings,
    profile_name: str = "dev",
) -> list[Detection]:
    """Pierwszy przebieg: wykrycia na co ``detect_every_n_frames``-tej klatce → odcinki."""
    started = time.perf_counter()
    builder: SegmentBuilder | None = None
    sampled = 0
    for index, frame, fps in _frames(input_path):
        if builder is None:
            stride_ms = round(settings.detect_every_n_frames * 1000 / fps)
            builder = SegmentBuilder(settings.hold_ms, stride_ms, settings.segment_iou)
        if index % settings.detect_every_n_frames != 0:
            continue
        t_ms = round(index * 1000 / fps)
        found: list[Detection] = []
        for detector in detectors:
            found.extend(detector.detect(frame, t_ms))
        builder.add_frame(t_ms, found)
        sampled += 1
    result = builder.finish() if builder is not None else []
    perf_logger.info(
        "perf stage=detect_video seconds=%.6f profile=%s frames=%d segments=%d",
        time.perf_counter() - started,
        profile_name,
        sampled,
        len(result),
    )
    return result


def _encoder_available(executable: str, name: str) -> bool:
    try:
        completed = subprocess.run(
            [executable, "-hide_banner", "-encoders"],
            capture_output=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0 and name.encode() in completed.stdout


def _choose_encoder(executable: str, wanted: str) -> str:
    if wanted == "libx264" or _encoder_available(executable, wanted):
        return wanted
    logger.warning("Koder %s niedostępny w ffmpeg: używam libx264.", wanted)
    return "libx264"


def mask_video(
    input_path: str,
    output_path: str,
    detections: list[Detection],
    settings: VisionSettings,
    profile_name: str = "dev",
) -> int:
    """Drugi przebieg: nakłada maski z listy na pełnej rozdzielczości i koduje obraz (bez dźwięku).

    Zwraca liczbę nałożonych masek. Klatki idą potokiem do ffmpeg (``libx264`` albo ``h264_nvenc``).
    """
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise MediaError("ffmpeg_missing", _NO_FFMPEG)
    mask_settings = MaskSettings.from_vision(settings)
    ordered = sorted(
        (d for d in detections if d.bbox is not None and d.status != "rejected"),
        key=lambda d: d.start_ms,
    )
    started = time.perf_counter()
    active: list[Detection] = []
    cursor = 0
    applied = 0
    process: subprocess.Popen[bytes] | None = None
    frames_written = 0
    try:
        for index, frame, fps in _frames(input_path):
            height, width = frame.shape[:2]
            if process is None:
                process = _start_encoder(executable, output_path, width, height, fps, settings)
            t_ms = round(index * 1000 / fps)
            while cursor < len(ordered) and ordered[cursor].start_ms <= t_ms:
                active.append(ordered[cursor])
                cursor += 1
            active = [d for d in active if d.end_ms >= t_ms]
            applied += apply_masks(frame, active, mask_settings)
            assert process.stdin is not None
            try:
                process.stdin.write(np.ascontiguousarray(frame).tobytes())
            except (BrokenPipeError, OSError) as exc:
                raise MediaError("video_encode_failed", _ENCODE) from exc
            frames_written += 1
    finally:
        if process is not None:
            if process.stdin is not None:
                try:
                    process.stdin.close()
                except OSError:
                    pass
            code = process.wait()
            if code != 0 and sys.exc_info()[0] is None:
                raise MediaError("video_encode_failed", _ENCODE)
    if process is None:
        raise MediaError("video_open_failed", _OPEN)
    perf_logger.info(
        "perf stage=mask_video seconds=%.6f profile=%s frames=%d masks=%d",
        time.perf_counter() - started,
        profile_name,
        frames_written,
        applied,
    )
    return applied


def _start_encoder(
    executable: str,
    output_path: str,
    width: int,
    height: int,
    fps: float,
    settings: VisionSettings,
) -> subprocess.Popen[bytes]:
    encoder = _choose_encoder(executable, settings.video_encoder)
    quality = (
        ["-cq", str(settings.video_crf)]
        if "nvenc" in encoder
        else ["-crf", str(settings.video_crf)]
    )
    command = [
        executable, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}", "-r", f"{fps:.6f}",
        "-i", "-",
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v", encoder, *quality, "-pix_fmt", "yuv420p", "-an",
        output_path,
    ]  # fmt: skip
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    creation = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    try:
        return subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creation,
        )
    except OSError as exc:
        raise MediaError("video_encode_failed", _ENCODE) from exc


def process_video(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
    """Kontrakt sekcja 4: wykrywa i maskuje twarze oraz tablice, zwraca listę ``Detection``.

    Przy zakresie bez ``face`` (np. tylko ``txt``, jeszcze niezaimplementowany) obraz jest tylko
    przekodowany bez masek. Modele ładują się leniwie przy pierwszej klatce.
    """
    profile_name = os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    settings = load_vision_settings(profile_name)
    detections: list[Detection] = []
    if "face" in config.scope:
        built = build_detectors(profile_name, settings)
        detections = detect_video(
            input_path, [built["face"], built["plate"]], settings, profile_name
        )
    if "txt" in config.scope:
        logger.warning("Zakres txt (tekst w kadrze) nie jest jeszcze zaimplementowany.")
    mask_video(input_path, output_path, detections, settings, profile_name)
    return detections


def register() -> None:
    """Podpina ``process_video`` pod rejestr pipeline (zamiast atrapy)."""
    register_video(process_video)


__all__ = ["SegmentBuilder", "detect_video", "mask_video", "process_video", "register"]
