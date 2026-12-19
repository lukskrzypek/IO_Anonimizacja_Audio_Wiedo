"""Tani detektor zmiany sceny (cięcia) dla harmonogramu detekcji tekstu.

Porównuje zmniejszone klatki w skali szarości (średnia bezwzględna różnica, 0–1). Liczy się
na każdej klatce, więc musi być bardzo tani; sam detektor tekstu jest wołany rzadziej.
"""

from __future__ import annotations

from typing import Any

import numpy as np

_SMALL = (64, 36)  # szerokość, wysokość miniatury


class SceneChangeDetector:
    """``update`` zwraca prawdę, gdy klatka różni się od poprzedniej bardziej niż próg.

    ``min_gap_ms`` ogranicza częstość wyzwoleń (szum, błyski, szybki montaż nie wymuszają
    detekcji na każdej klatce).
    """

    def __init__(self, threshold: float, min_gap_ms: int) -> None:
        self._threshold = threshold
        self._min_gap_ms = min_gap_ms
        self._previous: np.ndarray[Any, Any] | None = None
        self._last_trigger_ms: int | None = None

    def update(self, frame: np.ndarray[Any, Any], t_ms: int) -> bool:
        import cv2

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, _SMALL, interpolation=cv2.INTER_AREA).astype(np.float32)
        previous, self._previous = self._previous, small
        if previous is None:
            return False
        diff = float(np.abs(small - previous).mean()) / 255.0
        if diff < self._threshold:
            return False
        last = self._last_trigger_ms
        if last is not None and t_ms - last < self._min_gap_ms:
            return False
        self._last_trigger_ms = t_ms
        return True
