"""Maskowanie: obszar maski faktycznie zmienia piksele, reszta klatki zostaje, wynik jest silny."""

from __future__ import annotations

import numpy as np
import pytest

pytest.importorskip("cv2")

from core.types import Detection  # noqa: E402
from vision.masking import MaskSettings, apply_masks, pixel_region  # noqa: E402
from vision.settings import settings_from_dict  # noqa: E402

BBOX = (0.4, 0.3, 0.2, 0.3)


def _noise(width: int = 640, height: int = 360, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 255, size=(height, width, 3), dtype=np.uint8)


def _det(
    kind: str = "face",
    bbox: tuple[float, float, float, float] | None = BBOX,
    status: str = "auto",
) -> Detection:
    return Detection(
        id="det_0001",
        type=kind,
        start_ms=0,
        end_ms=1000,
        bbox=bbox,
        track_id=None,
        confidence=0.9,
        label=None,
        status=status,
    )


def _region(frame: np.ndarray, padding: float) -> tuple[int, int, int, int]:
    region = pixel_region(BBOX, frame.shape[1], frame.shape[0], padding)
    assert region is not None
    return region


@pytest.mark.parametrize("mode", ["pixelate", "blur"])
def test_mask_changes_region_and_leaves_rest_untouched(mode: str) -> None:
    original = _noise()
    frame = original.copy()
    settings = MaskSettings(mode=mode)
    assert apply_masks(frame, [_det()], settings) == 1
    x0, y0, x1, y1 = _region(frame, settings.padding)
    inside = np.abs(frame[y0:y1, x0:x1].astype(int) - original[y0:y1, x0:x1].astype(int))
    assert inside.mean() > 40  # szum zastąpiony gładkim obrazem
    outside = frame.copy()
    outside[y0:y1, x0:x1] = original[y0:y1, x0:x1]
    assert np.array_equal(outside, original)


def test_padding_enlarges_region() -> None:
    frame = _noise()
    tight = _region(frame, 0.0)
    padded = _region(frame, 0.15)
    assert padded[0] < tight[0] and padded[1] < tight[1]
    assert padded[2] > tight[2] and padded[3] > tight[3]
    assert pixel_region((0.0, 0.0, 1.0, 1.0), 100, 50, 0.5) == (0, 0, 100, 50)


def test_pixelate_leaves_only_block_information() -> None:
    frame = _noise()
    settings = MaskSettings(mode="pixelate", pixel_blocks=6)
    apply_masks(frame, [_det()], settings)
    x0, y0, x1, y1 = _region(frame, settings.padding)
    patch = frame[y0:y1, x0:x1].reshape(-1, 3)
    unique = len({tuple(pixel) for pixel in patch})
    short_blocks = 6
    long_blocks = round(max(x1 - x0, y1 - y0) / (min(x1 - x0, y1 - y0) / short_blocks)) + 1
    assert unique <= short_blocks * long_blocks


def test_mask_destroys_detail_beyond_recovery() -> None:
    """Po masce nie zostaje składowa wysokoczęstotliwościowa oryginału (korelacja ≈ 0)."""
    import cv2

    original = _noise(seed=3)
    x0, y0, x1, y1 = _region(original, 0.15)
    gray = cv2.cvtColor(original, cv2.COLOR_BGR2GRAY).astype(np.float32)
    detail = gray - cv2.GaussianBlur(gray, (0, 0), 2.0)
    for mode in ("pixelate", "blur"):
        frame = original.copy()
        apply_masks(frame, [_det()], MaskSettings(mode=mode))
        masked = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).astype(np.float32)
        remaining = masked - cv2.GaussianBlur(masked, (0, 0), 2.0)
        corr = np.corrcoef(detail[y0:y1, x0:x1].ravel(), remaining[y0:y1, x0:x1].ravel())[0, 1]
        assert abs(corr) < 0.1, mode
        lap_before = cv2.Laplacian(gray[y0:y1, x0:x1], cv2.CV_32F).var()
        lap_after = cv2.Laplacian(masked[y0:y1, x0:x1], cv2.CV_32F).var()
        assert lap_after < 0.02 * lap_before, mode


def test_full_resolution_4k_small_box() -> None:
    frame = _noise(3840, 2160)
    original = frame.copy()
    small = (0.5, 0.5, 0.01, 0.02)
    assert apply_masks(frame, [_det(bbox=small)], MaskSettings()) == 1
    assert not np.array_equal(frame, original)


def test_skips_rejected_audio_and_missing_bbox() -> None:
    frame = _noise()
    original = frame.copy()
    skipped = [
        _det(status="rejected"),
        _det(bbox=None),
        _det(kind="speech_pii", bbox=None),
        _det(kind="voice", bbox=BBOX),
    ]
    assert apply_masks(frame, skipped, MaskSettings()) == 0
    assert np.array_equal(frame, original)


def test_manual_and_approved_are_masked() -> None:
    frame = _noise()
    count = apply_masks(
        frame, [_det(status="manual"), _det(kind="plate", status="approved")], MaskSettings()
    )
    assert count == 2


def test_weak_masks_are_refused() -> None:
    with pytest.raises(ValueError):
        MaskSettings(pixel_blocks=64)
    with pytest.raises(ValueError):
        MaskSettings(mode="blur", blur_sigma_ratio=0.05)
    with pytest.raises(ValueError):
        MaskSettings(mode="fade")
    with pytest.raises(Exception, match="mask_pixel_blocks"):
        settings_from_dict({"mask_pixel_blocks": 64})
    with pytest.raises(Exception, match="mask_blur_sigma_ratio"):
        settings_from_dict({"mask_blur_sigma_ratio": 0.05})


def test_bad_frame_rejected() -> None:
    with pytest.raises(ValueError):
        apply_masks(np.zeros((10, 10), np.uint8), [_det()], MaskSettings())
