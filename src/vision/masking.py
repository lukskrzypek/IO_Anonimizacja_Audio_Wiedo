"""Maskowanie obszarów klatki na pełnej rozdzielczości według listy ``Detection``.

Dwa tryby (``mask_mode`` w profilu):

- ``pixelate``: obszar dzielony na co najwyżej ``mask_pixel_blocks`` bloków wzdłuż krótszego boku,
  każdy blok jest jednym kolorem. Informacja o rysach twarzy i znakach jest usunięta, nie ukryta.
- ``blur``: rozmycie gaussowskie z sigmą proporcjonalną do rozmiaru obszaru
  (``mask_blur_sigma_ratio`` × krótszy bok), więc zawsze „silne" bez względu na rozdzielczość.

Obszar jest powiększany o ``mask_padding`` z każdej strony. Maska jest nieprzezroczysta.
Konfiguracja nie pozwala jej osłabić: ``mask_pixel_blocks`` ≤ 12 i ``mask_blur_sigma_ratio`` ≥ 0,25
(walidacja w ``MaskSettings`` i ``VisionSettings``).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from core.types import Detection
from vision.settings import VisionSettings

Frame = npt.NDArray[np.uint8]

MASKED_TYPES = frozenset({"face", "plate", "text"})
MAX_PIXEL_BLOCKS = 12
MIN_BLUR_SIGMA_RATIO = 0.25


@dataclass(frozen=True)
class MaskSettings:
    mode: str = "pixelate"
    pixel_blocks: int = 6
    blur_sigma_ratio: float = 0.5
    padding: float = 0.15

    def __post_init__(self) -> None:
        if self.mode not in {"pixelate", "blur"}:
            raise ValueError("Tryb maski musi być pixelate albo blur.")
        if not 1 <= self.pixel_blocks <= MAX_PIXEL_BLOCKS:
            raise ValueError(f"pixel_blocks musi być z zakresu 1-{MAX_PIXEL_BLOCKS}.")
        if self.blur_sigma_ratio < MIN_BLUR_SIGMA_RATIO:
            raise ValueError(f"blur_sigma_ratio musi być >= {MIN_BLUR_SIGMA_RATIO}.")
        if not 0.0 <= self.padding <= 1.0:
            raise ValueError("padding musi być z zakresu [0, 1].")

    @classmethod
    def from_vision(cls, settings: VisionSettings) -> MaskSettings:
        return cls(
            mode=settings.mask_mode,
            pixel_blocks=settings.mask_pixel_blocks,
            blur_sigma_ratio=settings.mask_blur_sigma_ratio,
            padding=settings.mask_padding,
        )


def pixel_region(
    bbox: tuple[float, float, float, float], width: int, height: int, padding: float
) -> tuple[int, int, int, int] | None:
    """Znormalizowana ramka → ``(x0, y0, x1, y1)`` w pikselach, z zapasem, przycięta do klatki."""
    x, y, w, h = bbox
    pad_x = w * padding
    pad_y = h * padding
    x0 = int(np.floor((x - pad_x) * width))
    y0 = int(np.floor((y - pad_y) * height))
    x1 = int(np.ceil((x + w + pad_x) * width))
    y1 = int(np.ceil((y + h + pad_y) * height))
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(width, x1), min(height, y1)
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None
    return x0, y0, x1, y1


def _pixelate(region: Frame, blocks: int) -> Frame:
    import cv2

    height, width = region.shape[:2]
    short = min(width, height)
    block = max(1.0, short / blocks)
    small_w = max(1, round(width / block))
    small_h = max(1, round(height / block))
    small = cv2.resize(region, (small_w, small_h), interpolation=cv2.INTER_AREA)
    return np.asarray(
        cv2.resize(small, (width, height), interpolation=cv2.INTER_NEAREST), dtype=np.uint8
    )


def _blur(region: Frame, sigma_ratio: float) -> Frame:
    import cv2

    height, width = region.shape[:2]
    sigma = max(1.0, sigma_ratio * min(width, height))
    kernel = int(2 * np.ceil(3 * sigma) + 1)
    kernel = min(kernel, 2 * (max(width, height) // 2) + 1)  # nie większe niż obszar
    return np.asarray(cv2.GaussianBlur(region, (kernel, kernel), sigma), dtype=np.uint8)


def mask_region(frame: Frame, region: tuple[int, int, int, int], settings: MaskSettings) -> None:
    """Maskuje prostokąt ``(x0, y0, x1, y1)`` w miejscu (klatka BGR, pełna rozdzielczość)."""
    x0, y0, x1, y1 = region
    patch = frame[y0:y1, x0:x1]
    if settings.mode == "pixelate":
        frame[y0:y1, x0:x1] = _pixelate(patch, settings.pixel_blocks)
    elif settings.mode == "blur":
        frame[y0:y1, x0:x1] = _blur(patch, settings.blur_sigma_ratio)
    else:
        raise ValueError("Nieznany tryb maski.")


def apply_masks(
    frame: Frame,
    detections: Iterable[Detection],
    settings: MaskSettings,
) -> int:
    """Maskuje w miejscu wszystkie podane detekcje wideo. Zwraca liczbę nałożonych masek.

    Pomija detekcje bez ramki, typów audio i ``status == "rejected"`` (odrzucone przez redaktora).
    Wybór detekcji aktywnych w danej chwili należy do wołającego (``mask_video``).
    """
    if frame.ndim != 3 or frame.shape[2] != 3:
        raise ValueError("Klatka musi być tablicą H×W×3 (BGR).")
    height, width = frame.shape[:2]
    applied = 0
    for item in detections:
        if item.bbox is None or item.type not in MASKED_TYPES or item.status == "rejected":
            continue
        region = pixel_region(item.bbox, width, height, settings.padding)
        if region is None:
            continue
        mask_region(frame, region, settings)
        applied += 1
    return applied
