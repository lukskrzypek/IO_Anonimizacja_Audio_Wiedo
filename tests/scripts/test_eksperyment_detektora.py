"""scripts/eksperyment_detektora.py: dekoder SCRFD, warianty, bench bez cichego CPU."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import eksperyment_detektora as exp
import numpy as np
import pytest

from core.config import load_profile
from vision.settings import load_vision_settings


@dataclass
class _Input:
    name: str = "input.1"


class _FakeSession:
    """Zwraca jedną ramkę 16x16 w komórce (wiersz 1, kolumna 2) kroku 8 (pierwsza kotwica)."""

    def __init__(self) -> None:
        self.shapes: list[tuple[int, ...]] = []

    def get_inputs(self) -> list[_Input]:
        return [_Input()]

    def get_providers(self) -> list[str]:
        return ["CPUExecutionProvider"]

    def run(self, _names: Any, feed: dict[str, Any]) -> list[Any]:
        blob = feed["input.1"]
        self.shapes.append(tuple(blob.shape))
        height, width = blob.shape[2], blob.shape[3]
        outputs: list[Any] = []
        for stride in exp.SCRFD_STRIDES:
            outputs.append(np.zeros((height // stride * (width // stride) * 2, 1), np.float32))
        for stride in exp.SCRFD_STRIDES:
            outputs.append(np.zeros((height // stride * (width // stride) * 2, 4), np.float32))
        cols = width // 8
        index = (1 * cols + 2) * exp.SCRFD_ANCHORS
        outputs[0][index, 0] = 0.9
        outputs[3][index] = [1.0, 1.0, 1.0, 1.0]  # w jednostkach kroku: 8 px w każdą stronę
        return outputs


def _detector(variant: str) -> tuple[exp.ScrfdFaceDetector, _FakeSession]:
    settings = load_vision_settings("dev")
    profile = load_profile("dev")
    detector = exp.ScrfdFaceDetector(Path("brak.onnx"), settings, profile, variant)
    fake = _FakeSession()
    detector._session = fake
    return detector, fake


def test_scrfd_decodes_box_in_640_letterbox() -> None:
    detector, fake = _detector("a")
    frame = np.zeros((640, 640, 3), np.uint8)
    dets = detector.detect(frame)
    assert fake.shapes == [(1, 3, 640, 640)]
    assert len(dets) == 1
    x, y, w, h = dets[0].bbox  # type: ignore[misc]
    # środek kotwicy (16, 8) px, połowa boku 8 px → ramka 8..24 x 0..16 na 640x640
    assert (x, y, w, h) == pytest.approx((8 / 640, 0 / 640, 16 / 640, 16 / 640))
    assert dets[0].confidence == pytest.approx(0.9)


def test_scrfd_native_variant_pads_to_multiple_of_32() -> None:
    detector, fake = _detector("b")
    frame = np.zeros((100, 70, 3), np.uint8)
    detector.detect(frame)
    assert fake.shapes == [(1, 3, 128, 96)]


def test_scrfd_tiles_variant_runs_global_and_tiles() -> None:
    detector, fake = _detector("c")
    frame = np.zeros((900, 1300, 3), np.uint8)
    detector.detect(frame)
    assert detector.last_tile_count > 1
    assert len(fake.shapes) == detector.last_tile_count + 1  # przebieg globalny + kafelki


def test_yunet_has_no_native_variant() -> None:
    with pytest.raises(SystemExit):
        exp.build_detector("yunet", "b", "dev", "cpu", 0.05, None)


def test_bench_refuses_cuda_when_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    import onnxruntime as ort

    monkeypatch.setattr(ort, "get_available_providers", lambda: ["CPUExecutionProvider"])
    code = exp.main(["bench", "--device", "cuda", "--out-dir", "unused"])
    assert code == 2
