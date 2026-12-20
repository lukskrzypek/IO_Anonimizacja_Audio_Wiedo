"""Testy detektorów twarzy i tablic: pre/postprocessing na atrapach sesji i próbka syntetyczna."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pytest

from core.config import ConfigError, load_profile
from vision import detectors
from vision.detectors import (
    PlateDetector,
    YuNetFaceDetector,
    build_detectors,
    nms,
    tile_grid,
)
from vision.settings import load_vision_settings, settings_from_dict

pytest.importorskip("cv2")

ROOT = Path(__file__).resolve().parents[2]


class _FakeInput:
    name = "input"


class _FakeSession:
    def __init__(self, outputs: list[Any]) -> None:
        self.outputs = outputs
        self.calls = 0

    def get_inputs(self) -> list[_FakeInput]:
        return [_FakeInput()]

    def run(self, _names: Any, feeds: dict[str, Any]) -> list[Any]:
        self.calls += 1
        assert feeds["input"].dtype == np.float32
        assert feeds["input"].ndim == 4
        return self.outputs


def _patch_session(monkeypatch: pytest.MonkeyPatch, session: _FakeSession) -> None:
    monkeypatch.setattr(detectors._LazySession, "get", lambda self: session)


def _frame(width: int = 640, height: int = 640) -> np.ndarray:
    rng = np.random.default_rng(0)
    return rng.integers(0, 255, size=(height, width, 3), dtype=np.uint8)


def test_nms_removes_overlapping_lower_score() -> None:
    boxes = np.array([[0, 0, 10, 10], [1, 1, 11, 11], [50, 50, 60, 60]], dtype=np.float32)
    scores = np.array([0.9, 0.8, 0.7], dtype=np.float32)
    assert nms(boxes, scores, 0.5) == [0, 2]
    assert nms(np.zeros((0, 4), np.float32), np.zeros(0, np.float32), 0.5) == []


def test_tile_grid_covers_frame() -> None:
    tiles = tile_grid(3840, 2160, 960, 0.2)
    assert max(t[2] for t in tiles) == 3840
    assert max(t[3] for t in tiles) == 2160
    covered = np.zeros((2160, 3840), dtype=bool)
    for x0, y0, x1, y1 in tiles:
        assert x1 - x0 <= 960 and y1 - y0 <= 960
        covered[y0:y1, x0:x1] = True
    assert covered.all()
    assert tile_grid(800, 600, 960, 0.2) == [(0, 0, 800, 600)]


def test_settings_profiles_and_validation() -> None:
    dev = load_vision_settings("dev")
    gpu = load_vision_settings("gpu")
    # dev: kafelki wyłączone (testy włączają jawnie); gpu: tablice zawsze, twarze od 1280 px
    assert not dev.plate_tiles.enabled and not dev.face_tiles.enabled
    assert gpu.plate_tiles.enabled and gpu.plate_tiles.min_width == 0
    assert gpu.face_tiles.enabled and gpu.face_tiles.min_width == 1280
    for cfg in (gpu.plate_tiles, gpu.face_tiles):
        assert (cfg.size, cfg.overlap, cfg.global_pass) == (640, 0.25, True)
        assert cfg.max_tiles_per_frame == 48 and cfg.full_every_n_frames == 5
    assert dev.face_model_path.is_absolute()
    with pytest.raises(ConfigError):
        settings_from_dict({"unknown": 1})
    for bad in (
        {"plate_tiles": {"overlap": 1.0}},
        {"plate_tiles": {"size": 0}},
        {"face_tiles": {"max_tiles_per_frame": 0}},
        {"face_tiles": {"enabled": "yes"}},
        {"face_tiles": {"nope": 1}},
        {"face_tiles": "on"},
    ):
        with pytest.raises(ConfigError):
            settings_from_dict(bad)


def test_yunet_decodes_to_normalized_bbox(monkeypatch: pytest.MonkeyPatch) -> None:
    outputs: list[Any] = []
    sizes = [6400, 1600, 400]
    for n in sizes:
        outputs.append(np.zeros((1, n, 1), np.float32))  # cls
    for n in sizes:
        outputs.append(np.zeros((1, n, 1), np.float32))  # obj
    for n in sizes:
        outputs.append(np.zeros((1, n, 4), np.float32))  # bbox
    for n in sizes:
        outputs.append(np.zeros((1, n, 10), np.float32))  # kps
    index = 20 * 80 + 40
    outputs[0][0, index, 0] = 1.0
    outputs[3][0, index, 0] = 1.0
    outputs[6][0, index] = [0.5, 0.5, np.log(10.0), np.log(10.0)]
    _patch_session(monkeypatch, _FakeSession(outputs))
    settings = settings_from_dict({})
    detector = YuNetFaceDetector(settings, load_profile("dev"), "dev")
    found = detector.detect(_frame(), t_ms=1200)
    assert len(found) == 1
    item = found[0]
    assert item.type == "face" and item.status == "auto"
    assert item.start_ms == item.end_ms == 1200
    assert item.bbox is not None
    assert item.bbox == pytest.approx((0.44375, 0.19375, 0.125, 0.125), abs=1e-4)
    assert item.confidence == pytest.approx(1.0)


def _yunet_outputs(hot: tuple[int, int, int] | None) -> list[Any]:
    """Puste głowy YuNet; ``hot`` = (stride_index 0..2, cell, box side in cells of that stride)."""
    outputs: list[Any] = []
    sizes = [6400, 1600, 400]
    for dim in (1, 1, 4, 10):
        for n in sizes:
            outputs.append(np.zeros((1, n, dim), np.float32))
    if hot is not None:
        level, index, side = hot
        outputs[level][0, index, 0] = 1.0
        outputs[level + 3][0, index, 0] = 1.0
        outputs[level + 6][0, index] = [0.5, 0.5, np.log(side), np.log(side)]
    return outputs


def test_yunet_tiling_shifts_box_by_tile_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    """Wykrycie z kafelka (nie z przebiegu globalnego) dostaje przesunięcie narożnika kafelka."""
    width, height, tile = 2000, 1200, 960
    tiles = tile_grid(width, height, tile, 0.2)
    target = next(item for item in tiles if item[0] > 0)
    target_call = 2 + tiles.index(target)  # 1 = przebieg globalny

    class _LaterTile:
        def __init__(self) -> None:
            self.calls = 0

        def get_inputs(self) -> list[_FakeInput]:
            return [_FakeInput()]

        def run(self, _names: Any, feeds: dict[str, Any]) -> list[Any]:
            self.calls += 1
            hot = (0, 0, 4) if self.calls == target_call else None
            return _yunet_outputs(hot)

    session = _LaterTile()
    _patch_session(monkeypatch, session)
    settings = settings_from_dict({"face_tiles": {"enabled": True, "size": tile, "overlap": 0.2}})
    detector = YuNetFaceDetector(settings, load_profile("dev"), "dev")
    found = detector.detect(_frame(width, height))
    assert session.calls == 1 + len(tiles)
    assert len(found) == 1
    assert found[0].bbox is not None
    x0, y0, _x1, _y1 = target
    # komórka (0, 0), stride 8: środek 4 px, bok 32 px, więc lewy/górny brzeg jest ujemny
    # i zostaje obcięty do 0 kafelka. Przesunięcie o narożnik zostaje w ramce pełnej klatki.
    assert found[0].bbox[0] == pytest.approx(x0 / width, abs=1e-3)
    assert found[0].bbox[1] == pytest.approx(y0 / height, abs=1e-3)
    # kafelek 960 px jest skalowany do 640: bok 20 px na tensorze to 30 px na kafelku
    assert found[0].bbox[2] == pytest.approx(30 / width, abs=1e-3)


def test_yunet_tiling_min_width_skips_narrow_frames(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _FakeSession(_yunet_outputs(None))
    _patch_session(monkeypatch, session)
    settings = settings_from_dict({"face_tiles": {"enabled": True, "min_width": 1920}})
    detector = YuNetFaceDetector(settings, load_profile("dev"), "dev")
    assert detector.detect(_frame(1280, 720)) == []
    assert session.calls == 1


def test_yunet_bbox_is_relative_to_full_frame(monkeypatch: pytest.MonkeyPatch) -> None:
    """Klatka 1280×720 jest skalowana i dopełniana; ramka ma być normalizowana do pełnej klatki."""
    outputs: list[Any] = []
    sizes = [6400, 1600, 400]
    for dim in (1, 1, 4, 10):
        for n in sizes:
            outputs.append(np.zeros((1, n, dim), np.float32))
    index = 10 * 80 + 10  # środek: x=84, y=84 (w 640×640), kafel 8 px
    outputs[0][0, index, 0] = 1.0
    outputs[3][0, index, 0] = 1.0
    outputs[6][0, index] = [0.0, 0.0, np.log(8.0), np.log(8.0)]
    _patch_session(monkeypatch, _FakeSession(outputs))
    detector = YuNetFaceDetector(settings_from_dict({}), load_profile("dev"), "dev")
    (item,) = detector.detect(_frame(1280, 720))
    assert item.bbox is not None
    # skala 0,5: ramka 64 px w obrazie 640×640 to 128 px w klatce 1280×720
    x, y, w, h = item.bbox
    assert w == pytest.approx(64 / 640, abs=1e-4)
    assert h == pytest.approx(64 / 360, abs=1e-4)
    assert 0 <= x <= 1 and 0 <= y <= 1


def test_frame_validation() -> None:
    detector = PlateDetector(settings_from_dict({}), load_profile("dev"), "dev")
    with pytest.raises(ValueError):
        detector.detect(np.zeros((10, 10), np.uint8))


def test_build_detectors_uses_profile() -> None:
    found = build_detectors("dev")
    assert set(found) == {"face", "plate", "text"}
    assert found["face"].type == "face" and found["plate"].type == "plate"


@pytest.mark.skipif(
    not (ROOT / "models" / "face_detection_yunet_2023mar.onnx").is_file(),
    reason="brak wag YuNet (models/)",
)
def test_yunet_real_model_on_synthetic_frame() -> None:
    """Prawdziwy model na próbce syntetycznej: sprawdza zakresy, nie skuteczność."""
    detector = build_detectors("dev")["face"]
    for item in detector.detect(_frame(1280, 720), t_ms=0):
        assert item.bbox is not None
        assert all(0.0 <= v <= 1.0 for v in item.bbox)
