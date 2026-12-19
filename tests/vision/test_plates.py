"""Detektor tablic (A3.4): logika na atrapie backendu (``# ATRAPA``), próbki własne opcjonalnie.

Atrapa NIE sprawdza skuteczności modelu: weryfikuje konwersję ramek, kafelki, scalanie i próg.
Test na prawdziwych zdjęciach tablic włącza ``ANON_PLATE_TEST_IMAGES`` (katalog poza repo).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from core.config import load_profile
from vision import detectors
from vision.detectors import PlateDetector, build_detectors, plates_weights_ready, tile_grid
from vision.settings import VisionSettings, load_vision_settings, settings_from_dict

pytest.importorskip("cv2")

ROOT = Path(__file__).resolve().parents[2]


@dataclass
class _Box:
    x1: int
    y1: int
    x2: int
    y2: int


@dataclass
class _Result:  # ATRAPA: kształt wyniku open_image_models.DetectionResult
    bounding_box: _Box
    confidence: float


class _FakeBackend:  # ATRAPA backendu YOLOv9: zwraca zadane wyniki, liczy wywołania
    def __init__(self, results: list[_Result] | None = None) -> None:
        self.results = results or []
        self.shapes: list[tuple[int, ...]] = []

    def predict(self, image: Any) -> list[_Result]:
        self.shapes.append(tuple(image.shape))
        return self.results


_TILES_960 = {"enabled": True, "size": 960, "overlap": 0.2}


def _settings(tmp_path: Path, **overrides: Any) -> VisionSettings:
    weights = tmp_path / "plates.onnx"
    weights.write_bytes(b"x")
    base: dict[str, Any] = {"plate_model_path": str(weights)}
    base.update(overrides)
    return settings_from_dict(base)


def _detector(settings: VisionSettings, backend: _FakeBackend) -> PlateDetector:
    return PlateDetector(settings, load_profile("dev"), "dev", backend_factory=lambda: backend)


def _frame(width: int = 640, height: int = 640) -> np.ndarray:
    return np.random.default_rng(0).integers(0, 255, size=(height, width, 3), dtype=np.uint8)


def test_missing_weights_is_stub_and_warns_once(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    settings = settings_from_dict({"plate_model_path": str(tmp_path / "brak.onnx")})
    detector = PlateDetector(settings, load_profile("dev"), "dev")
    assert detector.is_stub
    with caplog.at_level(logging.WARNING, logger="vision.detectors"):
        assert detector.detect(_frame()) == []
        assert detector.detect(_frame()) == []
    warnings = [r for r in caplog.records if "ATRAPA" in r.getMessage()]
    assert len(warnings) == 1 and "brak wag" in warnings[0].getMessage()


def test_missing_package_is_stub(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(detectors, "_package_available", lambda: False)
    detector = PlateDetector(_settings(tmp_path), load_profile("dev"), "dev")
    assert detector.is_stub
    assert detector.detect(_frame()) == []


def test_plates_weights_ready_tracks_weights_and_package(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(detectors, "_package_available", lambda: True)
    monkeypatch.setattr(
        detectors,
        "load_vision_settings",
        lambda profile=None: _settings(tmp_path),
    )
    assert plates_weights_ready() is True
    monkeypatch.setattr(detectors, "_package_available", lambda: False)
    assert plates_weights_ready() is False


def test_box_conversion_to_normalized_bbox(tmp_path: Path) -> None:
    backend = _FakeBackend([_Result(_Box(288, 304, 352, 336), 0.9)])  # 64x32 px w kadrze 640x640
    detector = _detector(_settings(tmp_path), backend)
    (item,) = detector.detect(_frame(), t_ms=40)
    assert item.type == "plate" and item.start_ms == item.end_ms == 40
    assert item.bbox == pytest.approx((0.45, 0.475, 0.1, 0.05), abs=1e-4)
    assert item.confidence == pytest.approx(0.9)


def test_box_is_relative_to_full_frame_after_downscale(tmp_path: Path) -> None:
    # 2560x1440: detekcja na obrazie zmniejszonym, ramka wraca do pełnej klatki
    backend = _FakeBackend([_Result(_Box(100, 100, 200, 150), 0.8)])
    detector = _detector(_settings(tmp_path), backend)
    (item,) = detector.detect(_frame(2560, 1440))
    scaled_h, scaled_w = backend.shapes[0][:2]
    assert item.bbox == pytest.approx(
        (100 / scaled_w, 100 / scaled_h, 100 / scaled_w, 50 / scaled_h)
    )


def test_threshold_filters_low_scores(tmp_path: Path) -> None:
    backend = _FakeBackend(
        [_Result(_Box(10, 10, 60, 30), 0.14), _Result(_Box(100, 10, 160, 30), 0.16)]
    )
    detector = _detector(_settings(tmp_path, plate_score_threshold=0.15), backend)
    (item,) = detector.detect(_frame())
    assert item.confidence == pytest.approx(0.16)


def test_default_threshold_is_lower_than_package_default() -> None:
    assert load_vision_settings("dev").plate_score_threshold < 0.25
    assert load_vision_settings("gpu").plate_score_threshold < 0.25


def test_tiling_runs_extra_passes_and_merges_duplicates(tmp_path: Path) -> None:
    backend = _FakeBackend([_Result(_Box(10, 10, 90, 40), 0.7)])  # ta sama ramka w każdym przebiegu
    settings = _settings(tmp_path, plate_tiles=_TILES_960)
    detector = _detector(settings, backend)
    items = detector.detect(_frame(2000, 1000))
    tiles = tile_grid(2000, 1000, 960, 0.2)
    assert len(backend.shapes) == 1 + len(tiles)
    assert items  # ramka z przebiegu globalnego przetrwała scalanie NMS
    assert all(it.bbox is not None and 0 <= it.bbox[0] <= 1 for it in items)


def test_tile_box_shifted_by_tile_origin(tmp_path: Path) -> None:
    class _TileOnly(_FakeBackend):
        def predict(self, image: Any) -> list[_Result]:
            super().predict(image)
            # tylko kafelki (obraz 960 px szerokości) zwracają ramkę
            if image.shape[1] == 960 and len(self.shapes) > 1:
                return [_Result(_Box(0, 0, 100, 50), 0.9)] if len(self.shapes) == 3 else []
            return []

    backend = _TileOnly()
    detector = _detector(_settings(tmp_path, plate_tiles=_TILES_960), backend)
    frame = _frame(2000, 1000)
    items = detector.detect(frame)
    x0, y0, _, _ = tile_grid(2000, 1000, 960, 0.2)[1]
    (item,) = items
    assert item.bbox == pytest.approx((x0 / 2000, y0 / 1000, 100 / 2000, 50 / 1000))


def test_tiling_auto_only_for_large_frames(tmp_path: Path) -> None:
    backend = _FakeBackend()
    detector = _detector(
        _settings(tmp_path, plate_tiles={**_TILES_960, "min_width": 2400}), backend
    )
    detector.detect(_frame(1280, 720))
    assert len(backend.shapes) == 1
    detector.detect(_frame(2560, 1440))
    assert len(backend.shapes) > 2


def test_degenerate_boxes_are_dropped(tmp_path: Path) -> None:
    backend = _FakeBackend([_Result(_Box(50, 50, 50, 80), 0.9)])
    assert _detector(_settings(tmp_path), backend).detect(_frame()) == []


def test_build_detectors_has_plate_detector() -> None:
    assert isinstance(build_detectors("dev")["plate"], PlateDetector)


def test_plates_inactive_warning_follows_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    from core.pipeline import pipeline_warnings
    from vision import video

    monkeypatch.setattr(video, "plates_weights_ready", lambda: True)
    video.register()
    assert "plates_inactive" not in pipeline_warnings(("face",))
    monkeypatch.setattr(video, "plates_weights_ready", lambda: False)
    video.register()
    assert "plates_inactive" in pipeline_warnings(("face",))


_IMAGES = os.environ.get("ANON_PLATE_TEST_IMAGES")


@pytest.mark.skipif(
    not _IMAGES or not Path(_IMAGES or ".").is_dir(), reason="brak ANON_PLATE_TEST_IMAGES"
)
def test_real_images_detect_at_least_one_plate_each() -> None:
    """Własne zdjęcia z tablicami (poza repo): sprawdza, że model coś znajduje (nie skuteczność)."""
    import cv2

    detector = build_detectors("dev")["plate"]
    assert not getattr(detector, "is_stub", True), "pobierz wagi: scripts/download_models.py"
    files = [p for p in Path(_IMAGES or ".").iterdir() if p.suffix.lower() in {".jpg", ".png"}]
    assert files, "katalog ANON_PLATE_TEST_IMAGES jest pusty"
    for path in files:
        image = cv2.imread(str(path))
        assert image is not None, path.name
        assert detector.detect(image), f"nie wykryto tablicy: {path.name}"
