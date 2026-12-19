"""Kafelkowanie: mapowanie ramek, duplikaty na zakładce, limit kafelków, propagacja, harmonogram.

Atrapy (``# ATRAPA``) nie sprawdzają skuteczności modeli: weryfikują geometrię i scalanie.
Klatki testowe kodują swoje współrzędne w pikselach (kanał 0 = x // 10, kanał 1 = y // 10), więc
atrapa modelu odczytuje z wycinka, skąd go wycięto, i zwraca obiekty umieszczone w układzie klatki.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from core.config import load_profile
from core.types import Detection
from vision.detectors import PlateDetector
from vision.settings import TilesConfig, settings_from_dict
from vision.tiling import (
    merge_passes,
    plan_tiles,
    propagate_detections,
    run_passes,
    tile_grid,
)
from vision.video import _detect_scheduled

pytest.importorskip("cv2")

Box = tuple[float, float, float, float]  # x1, y1, x2, y2 w układzie klatki


def _encoded_frame(width: int, height: int) -> np.ndarray:
    frame = np.zeros((height, width, 3), np.uint8)
    frame[:, :, 0] = (np.arange(width)[None, :] // 10) % 256
    frame[:, :, 1] = (np.arange(height)[:, None] // 10) % 256
    return frame


def _origin(image: np.ndarray) -> tuple[int, int]:
    return int(image[0, 0, 0]) * 10, int(image[0, 0, 1]) * 10


def _oracle_tile(objects: list[Box], score: float = 0.9) -> Any:
    """ATRAPA modelu na wycinku: zwraca części obiektów widoczne w wycinku (też uciętych)."""

    def run(crop: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        ox, oy = _origin(crop)
        h, w = crop.shape[:2]
        boxes: list[list[float]] = []
        for x1, y1, x2, y2 in objects:
            cx1, cy1 = max(x1 - ox, 0.0), max(y1 - oy, 0.0)
            cx2, cy2 = min(x2 - ox, float(w)), min(y2 - oy, float(h))
            if cx2 > cx1 and cy2 > cy1:
                boxes.append([cx1, cy1, cx2, cy2])
        return (
            np.array(boxes, np.float32).reshape(-1, 4),
            np.full(len(boxes), score, np.float32),
        )

    return run


def _nothing(_frame: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    return np.zeros((0, 4), np.float32), np.zeros(0, np.float32)


_CFG = TilesConfig(enabled=True, size=640, overlap=0.25, global_pass=True)


def _sorted(boxes: np.ndarray) -> list[list[float]]:
    return sorted(boxes.round(1).tolist())


# --- mapowanie do współrzędnych oryginału -------------------------------------------


def test_edge_tile_is_shifted_inside_frame_and_boxes_map_back() -> None:
    """Kafelek brzegowy ma pełny rozmiar (przesunięty do środka), a ramka wraca na swoje miejsce."""
    width, height = 1000, 640
    tiles = tile_grid(width, height, 640, 0.25)
    assert tiles == [(0, 0, 640, 640), (360, 0, 1000, 640)]
    target: Box = (900.0, 100.0, 960.0, 150.0)  # widoczny tylko w kafelku brzegowym
    result = run_passes(
        _encoded_frame(width, height),
        _CFG,
        global_fn=_nothing,
        tile_fn=_oracle_tile([target]),
        intra_nms_iou=0.45,
        use_tiles=True,
    )
    assert result.tiles == 2 and not result.capped
    assert _sorted(result.boxes) == [list(target)]


def test_incomplete_tile_when_frame_smaller_than_tile() -> None:
    """Klatka niższa od kafelka: kafelki niepełne (wysokość 300), mapowanie nadal poprawne."""
    width, height = 1000, 300
    assert tile_grid(width, height, 640, 0.25) == [(0, 0, 640, 300), (360, 0, 1000, 300)]
    seen: list[tuple[int, ...]] = []
    target: Box = (950.0, 20.0, 990.0, 80.0)
    oracle = _oracle_tile([target])

    def tile_fn(crop: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        seen.append(crop.shape[:2])
        return oracle(crop)

    result = run_passes(
        _encoded_frame(width, height),
        _CFG,
        global_fn=_nothing,
        tile_fn=tile_fn,
        intra_nms_iou=0.45,
        use_tiles=True,
    )
    assert seen == [(300, 640), (300, 640)]
    assert _sorted(result.boxes) == [list(target)]


def test_frame_smaller_than_one_tile_uses_single_pass() -> None:
    """Klatka mieści się w kafelku: przebieg globalny wystarcza, kafelków nie ma."""
    calls = {"tile": 0}

    def tile_fn(crop: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        calls["tile"] += 1
        return _nothing(crop)

    result = run_passes(
        _encoded_frame(500, 400),
        _CFG,
        global_fn=_nothing,
        tile_fn=tile_fn,
        intra_nms_iou=0.45,
        use_tiles=True,
    )
    assert result.tiles == 0 and calls["tile"] == 0


def test_tiles_only_when_global_pass_disabled_maps_single_tile() -> None:
    cfg = TilesConfig(enabled=True, size=640, global_pass=False)
    target: Box = (100.0, 50.0, 200.0, 120.0)
    result = run_passes(
        _encoded_frame(500, 400),
        cfg,
        global_fn=_nothing,
        tile_fn=_oracle_tile([target]),
        intra_nms_iou=0.45,
        use_tiles=True,
    )
    assert result.tiles == 1 and _sorted(result.boxes) == [list(target)]


# --- duplikaty na zakładce ------------------------------------------------------------


def test_overlap_duplicates_and_cut_pieces_are_merged() -> None:
    """Obiekt w zakładce widzą dwa kafelki; obiekt na granicy jest w jednym ucięty. Zostają całe."""
    width, height = 1000, 640
    inside: Box = (500.0, 100.0, 600.0, 150.0)  # w zakładce 360..640: oba kafelki widzą całość
    straddle: Box = (620.0, 300.0, 720.0, 350.0)  # kafelek 0 widzi tylko 620..640
    result = run_passes(
        _encoded_frame(width, height),
        _CFG,
        global_fn=_nothing,
        tile_fn=_oracle_tile([inside, straddle]),
        intra_nms_iou=0.45,
        use_tiles=True,
    )
    assert _sorted(result.boxes) == sorted([list(inside), list(straddle)])


def test_merge_containment_only_across_passes() -> None:
    boxes = np.array([[0, 0, 100, 100], [10, 10, 40, 40]], np.float32)
    scores = np.array([0.9, 0.8], np.float32)
    same = merge_passes(boxes, scores, np.array([0, 0]), nms_iou=0.5, containment=0.9)
    other = merge_passes(boxes, scores, np.array([0, 1]), nms_iou=0.5, containment=0.9)
    assert sorted(same) == [0, 1]  # ten sam przebieg: nic nie ucinamy
    assert other == [0]  # mały w dużym z innego przebiegu: odpada


# --- limit liczby kafelków -------------------------------------------------------------


def _covers(tiles: list[tuple[int, int, int, int]], width: int, height: int) -> bool:
    mask = np.zeros((height, width), bool)
    for x0, y0, x1, y1 in tiles:
        mask[y0:y1, x0:x1] = True
    return bool(mask.all())


def test_plan_tiles_respects_limit_without_dropping_area() -> None:
    tiles, capped = plan_tiles(3840, 2160, 640, 0.25, 48)
    assert len(tiles) == 40 and not capped
    for limit in (24, 12, 4, 1):
        tiles, capped = plan_tiles(3840, 2160, 640, 0.25, limit)
        assert capped and len(tiles) <= limit
        assert _covers(tiles, 3840, 2160)


def test_run_passes_flags_capped_and_still_covers_frame() -> None:
    cfg = TilesConfig(enabled=True, size=640, overlap=0.25, max_tiles_per_frame=6)
    result = run_passes(
        _encoded_frame(2550, 1440),
        cfg,
        global_fn=_nothing,
        tile_fn=_oracle_tile([(2500.0, 1400.0, 2540.0, 1430.0)]),
        intra_nms_iou=0.45,
        use_tiles=True,
    )
    assert result.capped and result.tiles <= 6
    assert _sorted(result.boxes) == [[2500.0, 1400.0, 2540.0, 1430.0]]


# --- zgodność z wersją bez kafelków (duże obiekty) ------------------------------------


@dataclass
class _Box2:
    x1: int
    y1: int
    x2: int
    y2: int


@dataclass
class _Res:  # ATRAPA: kształt wyniku open_image_models.DetectionResult
    bounding_box: _Box2
    confidence: float


class _OracleBackend:  # ATRAPA backendu YOLOv9: obiekty w układzie klatki
    def __init__(self, objects: list[Box]) -> None:
        self.objects = objects
        self.calls = 0

    def predict(self, image: Any) -> list[_Res]:
        self.calls += 1
        ox, oy = _origin(image)
        h, w = image.shape[:2]
        found: list[_Res] = []
        for x1, y1, x2, y2 in self.objects:
            cx1, cy1 = max(x1 - ox, 0), max(y1 - oy, 0)
            cx2, cy2 = min(x2 - ox, w), min(y2 - oy, h)
            if cx2 > cx1 and cy2 > cy1:
                found.append(_Res(_Box2(int(cx1), int(cy1), int(cx2), int(cy2)), 0.9))
        return found


def _plate_detector(
    tmp_path: Path, backend: _OracleBackend, tiles: dict[str, Any]
) -> PlateDetector:
    weights = tmp_path / "plates.onnx"
    weights.write_bytes(b"x")
    settings = settings_from_dict({"plate_model_path": str(weights), "plate_tiles": tiles})
    return PlateDetector(settings, load_profile("dev"), "dev", backend_factory=lambda: backend)


def test_large_objects_same_with_and_without_tiles(tmp_path: Path) -> None:
    frame = _encoded_frame(1280, 720)
    big: list[Box] = [(300.0, 200.0, 700.0, 350.0), (800.0, 400.0, 1200.0, 560.0)]
    plain = _plate_detector(tmp_path, _OracleBackend(big), {"enabled": False})
    tiled_backend = _OracleBackend(big)
    tiled = _plate_detector(tmp_path, tiled_backend, {"enabled": True, "size": 640})
    without = plain.detect(frame, 0)
    with_tiles = tiled.detect(frame, 0)
    assert tiled_backend.calls > 1 and tiled.last_tile_count > 0
    assert len(without) == len(with_tiles) == 2
    boxes_a = sorted(d.bbox for d in without if d.bbox)
    boxes_b = sorted(d.bbox for d in with_tiles if d.bbox)
    for left, right in zip(boxes_a, boxes_b, strict=True):
        assert left == pytest.approx(right, abs=1e-6)


def test_small_object_found_only_with_tiles_is_kept(tmp_path: Path) -> None:
    """Wykrycie z kafelka (którego przebieg globalny nie widzi) trafia do wyniku."""

    class _TileOnly(_OracleBackend):
        def predict(self, image: Any) -> list[_Res]:
            if image.shape[1] > 700:  # przebieg globalny (cała klatka): model nic nie widzi
                self.calls += 1
                return []
            return super().predict(image)

    small: Box = (1000.0, 600.0, 1040.0, 620.0)
    detector = _plate_detector(tmp_path, _TileOnly([small]), {"enabled": True, "size": 640})
    (item,) = detector.detect(_encoded_frame(1280, 720), 0)
    assert item.bbox == pytest.approx((1000 / 1280, 600 / 720, 40 / 1280, 20 / 720), abs=1e-4)


# --- propagacja i harmonogram w wideo ---------------------------------------------------


def _det(det_id: str, kind: str, bbox: tuple[float, float, float, float], t_ms: int) -> Detection:
    return Detection(det_id, kind, t_ms, t_ms, bbox, None, 0.8, None, "auto")


def test_propagate_adds_only_boxes_missing_in_current() -> None:
    prev = [
        _det("a", "plate", (0.1, 0.1, 0.1, 0.05), 0),
        _det("b", "plate", (0.6, 0.6, 0.1, 0.05), 0),
    ]
    cur = [_det("c", "plate", (0.101, 0.1, 0.1, 0.05), 40)]  # ta sama co "a", lekko przesunięta
    merged = propagate_detections(prev, cur, 40, 0.5)
    assert [d.id for d in merged] == ["c", "plate_40_001"]
    carried = merged[1]
    assert carried.bbox == (0.6, 0.6, 0.1, 0.05) and carried.start_ms == carried.end_ms == 40
    assert carried.confidence == 0.8


def test_intermediate_frames_use_global_pass_and_propagate(tmp_path: Path) -> None:
    class _TileOnly(_OracleBackend):
        def predict(self, image: Any) -> list[_Res]:
            if image.shape[1] > 700:
                self.calls += 1
                return []
            return super().predict(image)

    small: Box = (1000.0, 600.0, 1040.0, 620.0)
    backend = _TileOnly([small])
    detector = _plate_detector(
        tmp_path, backend, {"enabled": True, "size": 640, "full_every_n_frames": 3}
    )
    frame = _encoded_frame(1280, 720)
    full = detector.detect(frame, 0, full=True)
    calls_after_full = backend.calls
    middle = detector.detect(frame, 40, full=False)
    assert backend.calls == calls_after_full + 1  # tylko przebieg globalny
    assert len(full) == len(middle) == 1
    assert middle[0].start_ms == 40 and middle[0].bbox == full[0].bbox
    detector.reset_state()
    assert len(detector.detect(frame, 80, full=False)) == 1  # bez poprzedniej: pełne kafelkowanie


def test_video_schedule_full_every_n_calls() -> None:
    class _Fake:
        type = "plate"
        tile_stride = 3

        def __init__(self) -> None:
            self.flags: list[bool] = []

        def detect(self, frame: Any, t_ms: int = 0, full: bool = True) -> list[Detection]:
            self.flags.append(full)
            return []

    class _NoTiles:
        type = "text"

        def __init__(self) -> None:
            self.calls = 0

        def detect(self, frame: Any, t_ms: int = 0) -> list[Detection]:
            self.calls += 1
            return []

    fake, plain = _Fake(), _NoTiles()
    frame = np.zeros((4, 4, 3), np.uint8)
    for index in range(7):
        _detect_scheduled(fake, frame, index, index)
        _detect_scheduled(plain, frame, index, index)
    assert fake.flags == [True, False, False, True, False, False, True]
    assert plain.calls == 7
