"""Moduł wideo: detekcja → segmenty ``Detection`` → maskowanie → plik (CONTRACTS.md sekcja 4).

``process_video`` działa dwuprzebiegowo: najpierw detekcja na (przeskalowanych) klatkach i scalanie
wykryć w odcinki, potem maskowanie pełnej rozdzielczości według gotowej listy. Dzięki temu redaktor
może zmienić listę (``status``/``bbox``) i wywołać ``mask_video`` jeszcze raz.

Zakres: ``face`` obejmuje twarze i tablice; ``txt`` to tekst w kadrze (sam detektor bloków,
bez odczytu treści; rzadsze próbkowanie i cięcia sceny, patrz ``detect_video``).
Odcinki bez śledzenia (tydzień 5): ramka odcinka to suma ramek z kolejnych klatek (maska większa,
ale bezpieczna), a ``hold_ms`` przedłuża maskę po chwilowej utracie detekcji.
"""

from __future__ import annotations

import json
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
from core.registry import (
    register_video,
    register_video_masker,
    register_video_originals,
    set_plates_active,
    set_text_active,
)
from core.types import Detection
from vision.detectors import (
    Detector,
    Frame,
    build_detectors,
    plates_weights_ready,
    text_weights_ready,
)
from vision.masking import MaskSettings, apply_masks
from vision.scene import SceneChangeDetector
from vision.settings import VisionSettings, load_vision_settings

perf_logger = logging.getLogger("perf")
logger = logging.getLogger(__name__)

_OPEN = "Nie udało się otworzyć nagrania wideo."
_FPS = "Nie udało się odczytać liczby klatek na sekundę."
_NO_FFMPEG = "Nie znaleziono programu ffmpeg. Zainstaluj FFmpeg i dodaj go do PATH."
_NO_FFPROBE = "Nie znaleziono programu ffprobe. Zainstaluj FFmpeg i dodaj go do PATH."
_ENCODE = "Nie udało się zakodować obrazu."
_PROBE = "Nie udało się odczytać parametrów obrazu."
_TEXT = "text"
_MAX_GROWTH = 2.0  # największy dopuszczalny wzrost ramki odcinka przy scalaniu
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_encoder_cache: dict[tuple[str, str], str] = {}


@dataclass
class _Segment:
    kind: str
    box: list[float]  # x1, y1, x2, y2 (znormalizowane), suma ramek członków
    start_ms: int
    last_seen_ms: int
    confidence: float
    end_cap_ms: int | None = None  # koniec wymuszony cięciem sceny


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

    def __init__(
        self,
        hold_ms: int,
        stride_ms: int,
        merge_iou: float,
        kind_stride_ms: dict[str, int] | None = None,
    ) -> None:
        self._hold_ms = hold_ms
        self._stride_ms = stride_ms
        self._kind_stride_ms = kind_stride_ms or {}
        self._merge_iou = merge_iou
        self._active: list[_Segment] = []
        self._done: list[_Segment] = []

    def add_frame(self, t_ms: int, found: list[Detection]) -> None:
        still: list[_Segment] = []
        for segment in self._active:
            if t_ms > segment.last_seen_ms + self._hold_for(segment.kind):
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

    def _stride_for(self, kind: str) -> int:
        return self._kind_stride_ms.get(kind, self._stride_ms)

    def _hold_for(self, kind: str) -> int:
        # rzadziej próbkowany rodzaj (tekst) nie może gasnąć między próbkami
        return max(self._hold_ms, self._kind_stride_ms.get(kind, 0))

    def cut(self, t_ms: int, kind: str) -> None:
        """Cięcie sceny w chwili ``t_ms``: odcinki rodzaju ``kind`` kończą się przed cięciem."""
        still: list[_Segment] = []
        for segment in self._active:
            if segment.kind == kind:
                segment.end_cap_ms = max(segment.last_seen_ms, t_ms - 1)
                self._done.append(segment)
            else:
                still.append(segment)
        self._active = still

    def _end_ms(self, segment: _Segment) -> int:
        natural = segment.last_seen_ms + max(self._hold_ms, self._stride_for(segment.kind))
        if segment.end_cap_ms is None:
            return natural
        return min(natural, segment.end_cap_ms)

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
                    end_ms=self._end_ms(segment),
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


@dataclass(frozen=True)
class _VideoMeta:
    """Rozmiar zakodowany, kodek i obrót z displaymatrix (stopnie przeciwnie do zegara)."""

    codec: str
    width: int
    height: int
    rotation: int


def _open_capture(path: str) -> Any:
    import cv2

    capture = cv2.VideoCapture(path)
    if not capture.isOpened():
        raise MediaError("video_open_failed", _OPEN)
    # 1: OpenCV samo obraca klatkę według displaymatrix. Gdy build tego nie robi,
    # ``_frames`` obraca ją z metadanych ffprobe, żeby nie zrobić tego dwa razy.
    capture.set(cv2.CAP_PROP_ORIENTATION_AUTO, 1)
    return capture


def _frames(path: str) -> Iterator[tuple[int, np.ndarray[Any, Any], float]]:
    """Kolejne klatki ``(indeks, BGR, fps)`` już w orientacji do wyświetlenia.

    Czas klatki to ``indeks * 1000 / fps``. Wyjście nie dostaje metadanych obrotu:
    piksele są już obrócone, więc maska jest w tym samym miejscu co na podglądzie.
    """
    import cv2

    meta = _probe_video(path)
    capture = _open_capture(path)
    manual: bool | None = None
    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        if not fps > 0:
            raise MediaError("video_fps_invalid", _FPS)
        index = 0
        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if manual is None:
                manual = _opencv_left_rotation(frame, meta)
            if manual:
                frame = _rotate_ccw(frame, meta.rotation)
            yield index, frame, fps
            index += 1
    finally:
        capture.release()


def _opencv_left_rotation(frame: np.ndarray[Any, Any], meta: _VideoMeta) -> bool:
    """Prawda, gdy klatka ma wciąż rozmiar zakodowany, a metadane każą ją obrócić o 90°."""
    quarter = meta.rotation % 360 in {90, 270}
    if not quarter:
        return False
    height, width = frame.shape[:2]
    return width == meta.width and height == meta.height


def _rotate_ccw(frame: np.ndarray[Any, Any], degrees: int) -> np.ndarray[Any, Any]:
    import cv2

    turns = degrees % 360
    if turns == 90:
        return np.asarray(cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE))
    if turns == 180:
        return np.asarray(cv2.rotate(frame, cv2.ROTATE_180))
    if turns == 270:
        return np.asarray(cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE))
    return frame


def _probe_video(path: str) -> _VideoMeta:
    executable = shutil.which("ffprobe")
    if executable is None:
        raise MediaError("ffprobe_missing", _NO_FFPROBE)
    command = [
        executable, "-v", "error", "-print_format", "json", "-show_streams", path,
    ]  # fmt: skip
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=30,
            creationflags=_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MediaError("video_probe_failed", _PROBE) from exc
    if completed.returncode != 0:
        raise MediaError("video_probe_failed", _PROBE)
    try:
        data = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise MediaError("video_probe_failed", _PROBE) from exc
    streams = data.get("streams") if isinstance(data, dict) else None
    if not isinstance(streams, list):
        raise MediaError("video_probe_failed", _PROBE)
    for stream in streams:
        if isinstance(stream, dict) and stream.get("codec_type") == "video":
            return _meta_from_stream(stream)
    raise MediaError("video_probe_failed", _PROBE)


def _meta_from_stream(stream: dict[str, Any]) -> _VideoMeta:
    codec = stream.get("codec_name")
    width = stream.get("width")
    height = stream.get("height")
    if not isinstance(codec, str) or not isinstance(width, int) or not isinstance(height, int):
        raise MediaError("video_probe_failed", _PROBE)
    return _VideoMeta(codec.lower(), width, height, _rotation_ccw(stream))


def _rotation_ccw(stream: dict[str, Any]) -> int:
    """Stopnie przeciwnie do zegara z displaymatrix (albo ze znacznika ``rotate``)."""
    side = stream.get("side_data_list")
    if isinstance(side, list):
        for item in side:
            if isinstance(item, dict) and isinstance(item.get("rotation"), (int, float)):
                return int(round(float(item["rotation"]))) % 360
    tags = stream.get("tags")
    if isinstance(tags, dict) and isinstance(tags.get("rotate"), str):
        try:
            return int(round(float(tags["rotate"]))) % 360
        except ValueError:
            return 0
    return 0


def _detect_scheduled(
    detector: Detector, frame: Frame, t_ms: int, call_index: int
) -> list[Detection]:
    """Pełne kafelkowanie co ``tile_stride`` wywołań, w pozostałych przebieg globalny z propagacją.

    Detektory bez kafelków (``tile_stride`` brak albo 0) są wołane jak dotąd.
    """
    stride = getattr(detector, "tile_stride", 0)
    if not isinstance(stride, int) or stride <= 0:
        return detector.detect(frame, t_ms)
    tiled: Any = detector
    return list(tiled.detect(frame, t_ms, full=call_index % stride == 0))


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
    # tekst ma własny, rzadszy harmonogram: co N klatek i przy cięciu sceny
    text_detectors = [d for d in detectors if d.type == _TEXT]
    other_detectors = [d for d in detectors if d.type != _TEXT]
    scene = (
        SceneChangeDetector(settings.scene_change_threshold, settings.scene_change_min_gap_ms)
        if text_detectors
        else None
    )
    text_every = settings.text_detect_every_n_frames
    for detector in other_detectors:
        reset = getattr(detector, "reset_state", None)
        if callable(reset):
            reset()
    other_calls = 0
    for index, frame, fps in _frames(input_path):
        t_ms = round(index * 1000 / fps)
        if builder is None:
            stride_ms = round(settings.detect_every_n_frames * 1000 / fps)
            kind_stride = {_TEXT: round(text_every * 1000 / fps)} if text_detectors else None
            builder = SegmentBuilder(settings.hold_ms, stride_ms, settings.segment_iou, kind_stride)
        changed = scene.update(frame, t_ms) if scene is not None else False
        run_other = bool(other_detectors) and index % settings.detect_every_n_frames == 0
        run_text = bool(text_detectors) and (index % text_every == 0 or changed)
        if changed:
            builder.cut(t_ms, _TEXT)
        if not run_other and not run_text:
            continue
        found: list[Detection] = []
        if run_other:
            for detector in other_detectors:
                found.extend(_detect_scheduled(detector, frame, t_ms, other_calls))
            other_calls += 1
        if run_text:
            for detector in text_detectors:
                found.extend(detector.detect(frame, t_ms))
        builder.add_frame(t_ms, found)
        sampled += 1
    result = builder.finish() if builder is not None else []
    elapsed = time.perf_counter() - started
    per_frame = (elapsed / sampled * 1000) if sampled else 0.0
    perf_logger.info(
        "perf stage=detect_video seconds=%.6f profile=%s frames=%d segments=%d ms_per_frame=%.3f",
        elapsed,
        profile_name,
        sampled,
        len(result),
        per_frame,
    )
    return result


def clear_encoder_cache() -> None:
    """Czyści zapamiętany wybór kodera (testy i zmiana buildu FFmpeg w tym samym procesie)."""
    _encoder_cache.clear()


def _encoder_available(executable: str, name: str) -> bool:
    try:
        completed = subprocess.run(
            [executable, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0 and name in completed.stdout


def _probe_encode(executable: str, name: str) -> bool:
    """Jedna klatka próbna. NVENC bywa na liście koderów, a i tak nie wstaje bez karty."""
    command = [
        executable, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=256x256:r=1",
        "-frames:v", "1", "-c:v", name, "-f", "null", "-",
    ]  # fmt: skip
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=20,
            creationflags=_NO_WINDOW if sys.platform == "win32" else 0,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def choose_encoder(executable: str, wanted: str) -> str:
    """Wybiera koder. ``h264_nvenc`` i ``hevc_nvenc`` tylko po udanej próbie jednej klatki.

    Inaczej ``libx264``. Wynik jest zapamiętywany. NVENC jest oznaczany w logu jako
    niesprawdzony na GPU: próba jednej klatki nie jest pomiarem na RTX.
    """
    key = (executable, wanted)
    cached = _encoder_cache.get(key)
    if cached is not None:
        return cached
    chosen = _select_encoder(executable, wanted)
    _encoder_cache[key] = chosen
    nvenc = "unverified_on_gpu" if "nvenc" in wanted else "n/a"
    logger.info("encoder wanted=%s chosen=%s nvenc=%s", wanted, chosen, nvenc)
    return chosen


def _select_encoder(executable: str, wanted: str) -> str:
    if wanted == "libx264":
        return "libx264"
    listed = _encoder_available(executable, wanted)
    if "nvenc" in wanted:
        if listed and _probe_encode(executable, wanted):
            return wanted
        logger.warning(
            "Koder %s niedostępny albo próba kodowania nieudana: używam libx264.",
            wanted,
        )
        return "libx264"
    if listed:
        return wanted
    logger.warning("Koder %s niedostępny w ffmpeg: używam libx264.", wanted)
    return "libx264"


def _wanted_encoder(settings: VisionSettings, codec: str) -> str:
    """H.265 na wejściu zostaje H.265: ``libx265`` albo, w profilu z NVENC, ``hevc_nvenc``."""
    if codec in {"hevc", "h265"}:
        if "nvenc" in settings.video_encoder:
            return "hevc_nvenc"
        return "libx265"
    return settings.video_encoder


def mask_video(
    input_path: str,
    output_path: str,
    detections: list[Detection],
    settings: VisionSettings,
    profile_name: str = "dev",
) -> int:
    """Drugi przebieg: nakłada maski z listy na pełnej rozdzielczości i koduje obraz (bez dźwięku).

    Zwraca liczbę nałożonych masek. Klatki idą potokiem do ffmpeg. H.265 zostaje H.265
    (``libx265``, a przy koderze NVENC w profilu ``hevc_nvenc``). NVENC tylko po próbie.
    """
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise MediaError("ffmpeg_missing", _NO_FFMPEG)
    meta = _probe_video(input_path)
    encoder = choose_encoder(executable, _wanted_encoder(settings, meta.codec))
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
                process = _start_encoder(
                    executable, output_path, width, height, fps, settings, encoder
                )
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
    elapsed = time.perf_counter() - started
    per_frame = (elapsed / frames_written * 1000) if frames_written else 0.0
    perf_logger.info(
        "perf stage=mask_video seconds=%.6f profile=%s frames=%d masks=%d ms_per_frame=%.3f",
        elapsed,
        profile_name,
        frames_written,
        applied,
        per_frame,
    )
    return applied


def _start_encoder(
    executable: str,
    output_path: str,
    width: int,
    height: int,
    fps: float,
    settings: VisionSettings,
    encoder: str,
) -> subprocess.Popen[bytes]:
    quality = (
        ["-cq", str(settings.video_crf)]
        if "nvenc" in encoder
        else ["-crf", str(settings.video_crf)]
    )
    speed = ["-preset", "veryfast"] if encoder == "libx265" else []
    tag = ["-tag:v", "hvc1"] if encoder in {"libx265", "hevc_nvenc"} else []
    command = [
        executable, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}", "-r", f"{fps:.6f}",
        "-i", "-",
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v", encoder, *speed, *quality, *tag, "-pix_fmt", "yuv420p", "-an",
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
    """Kontrakt sekcja 4: wykrywa i maskuje twarze, tablice (``face``) i tekst (``txt``).

    Przy zakresie bez ``face`` i ``txt`` obraz jest tylko przekodowany bez masek.
    Modele ładują się leniwie przy pierwszej klatce.
    """
    profile_name = os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    settings = load_vision_settings(profile_name)
    detections: list[Detection] = []
    selected: list[Detector] = []
    if "face" in config.scope or "txt" in config.scope:
        built = build_detectors(profile_name, settings)
        if "face" in config.scope:
            selected.extend([built["face"], built["plate"]])
        if "txt" in config.scope:
            selected.append(built["text"])
    if selected:
        detections = detect_video(input_path, selected, settings, profile_name)
    mask_video(input_path, output_path, detections, settings, profile_name)
    return detections


def mask_video_registered(input_path: str, output_path: str, detections: list[Detection]) -> int:
    """Adapter rejestru (v0.6): ``mask_video`` z ustawieniami bieżącego profilu."""
    profile_name = os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    settings = load_vision_settings(profile_name)
    return mask_video(input_path, output_path, detections, settings, profile_name)


def register() -> None:
    """Podpina ``process_video``, masker renderu i sondę wag tablic. Nie jest wołane przy imporcie.

    Przy starcie robi to ``core.bootstrap.register_all`` (także z ``python -m core.pipeline``
    i, w P5, przy starcie API).
    """
    from vision.originals import registry_extract, registry_restore

    register_video(process_video)
    register_video_originals(registry_extract, registry_restore)
    register_video_masker(mask_video_registered)
    set_plates_active(plates_weights_ready)
    set_text_active(text_weights_ready)


__all__ = [
    "SegmentBuilder",
    "choose_encoder",
    "clear_encoder_cache",
    "detect_video",
    "mask_video",
    "mask_video_registered",
    "process_video",
    "register",
]
