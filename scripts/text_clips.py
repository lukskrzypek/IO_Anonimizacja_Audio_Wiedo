"""Syntetyczne klatki i klipy z tekstem (ffmpeg `drawtext`) wraz z prawdą podstawową.

Wspólne dla `tests/vision/test_text.py` i `scripts/measure_text.py`. Prawda podstawowa każdego
napisu to prostokąt pikseli różniących się od tła po narysowaniu samego tego napisu (bez zgadywania
metryk czcionki). Jeden napis = jeden prostokąt.

Czcionka: systemowa (Windows: Arial, Linux: DejaVu Sans). Polskie znaki idą przez `textfile`
(UTF-8), żeby nie zależeć od kodowania wiersza poleceń.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

_FONT_CANDIDATES = (
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/Library/Fonts/Arial.ttf",
)
BACKGROUND = "0x305070"
DIFF_THRESHOLD = 40  # suma różnic kanałów, od której piksel liczy się jako tekst


@dataclass(frozen=True)
class TextItem:
    text: str
    size: int
    x: int
    y: int
    color: str = "white"


def font_path() -> str | None:
    for candidate in _FONT_CANDIDATES:
        if Path(candidate).is_file():
            return candidate
    return None


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and font_path() is not None


def _escape(path: str) -> str:
    # filtr ffmpeg: dwukropek dysku trzeba zabezpieczyć
    return path.replace("\\", "/").replace(":", "\\:")


def _drawtext(item: TextItem, workdir: Path, index: int, x_expr: str | None = None) -> str:
    text_file = workdir / f"item_{index}.txt"
    text_file.write_text(item.text, encoding="utf-8")
    font = font_path()
    assert font is not None
    x = x_expr if x_expr is not None else str(item.x)
    return (
        f"drawtext=fontfile='{_escape(font)}':textfile='{_escape(str(text_file))}':"
        f"fontsize={item.size}:fontcolor={item.color}:x={x}:y={item.y}"
    )


def _run(command: list[str]) -> None:
    completed = subprocess.run(
        command, capture_output=True, check=False, text=True, encoding="utf-8", errors="replace"
    )
    if completed.returncode != 0:
        raise RuntimeError(completed.stderr[-300:])


def render_frame(
    width: int, height: int, items: list[TextItem], background: str = "color"
) -> np.ndarray[Any, Any]:
    """Jedna klatka BGR z napisami. ``background``: ``color`` (jednolite) albo ``testsrc2``."""
    import cv2

    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        source = (
            f"color=c={BACKGROUND}:s={width}x{height}:d=1"
            if background == "color"
            else f"testsrc2=s={width}x{height}:d=1"
        )
        chain = ",".join(_drawtext(item, workdir, i) for i, item in enumerate(items)) or "null"
        out = workdir / "frame.png"
        _run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i", source,
             "-vf", chain, "-frames:v", "1", str(out)]
        )  # fmt: skip
        image = cv2.imread(str(out))
    assert image is not None
    return np.asarray(image)


def ground_truth(
    width: int, height: int, item: TextItem, background: str = "color"
) -> tuple[int, int, int, int]:
    """Prostokąt ``x1, y1, x2, y2`` pikseli napisu (różnica względem tła bez napisu)."""
    base = render_frame(width, height, [], background).astype(np.int32)
    with_text = render_frame(width, height, [item], background).astype(np.int32)
    changed = np.abs(with_text - base).sum(axis=2) > DIFF_THRESHOLD
    ys, xs = np.nonzero(changed)
    if len(xs) == 0:
        raise RuntimeError("Napis nie został narysowany (poza kadrem?).")
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def coverage(truth: tuple[int, int, int, int], boxes: list[tuple[int, int, int, int]]) -> float:
    """Jaka część prostokąta prawdy jest pokryta sumą prostokątów ``boxes``."""
    x1, y1, x2, y2 = truth
    mask = np.zeros((y2 - y1, x2 - x1), dtype=bool)
    for bx1, by1, bx2, by2 in boxes:
        ix1, iy1 = max(x1, bx1), max(y1, by1)
        ix2, iy2 = min(x2, bx2), min(y2, by2)
        if ix2 > ix1 and iy2 > iy1:
            mask[iy1 - y1 : iy2 - y1, ix1 - x1 : ix2 - x1] = True
    return float(mask.mean())


def make_clip(
    path: Path,
    width: int,
    height: int,
    items: list[TextItem],
    seconds: int = 3,
    fps: int = 10,
    scroll_px_per_s: int = 0,
) -> None:
    """Klip MP4 (H.264) z napisami; ``scroll_px_per_s`` przesuwa je w lewo (napis w ruchu)."""
    with tempfile.TemporaryDirectory() as tmp:
        workdir = Path(tmp)
        chains = []
        for i, item in enumerate(items):
            expr = f"{item.x}-{scroll_px_per_s}*t" if scroll_px_per_s else None
            if expr is not None:
                expr = f"'{expr}'"
            chains.append(_drawtext(item, workdir, i, expr))
        chain = ",".join(chains) or "null"
        _run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i", f"color=c={BACKGROUND}:s={width}x{height}:r={fps}:d={seconds}",
             "-vf", chain, "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12",
             "-pix_fmt", "yuv420p", str(path)]
        )  # fmt: skip


# Zestaw napisów: PL i EN, różne rozmiary i kolory (720p; dla 1080p skalowane współczynnikiem).
def standard_items(scale: float = 1.0) -> list[TextItem]:
    def s(v: int) -> int:
        return round(v * scale)

    return [
        TextItem("Zażółć gęślą jaźń", s(18), s(40), s(30)),
        TextItem("Breaking news: city council vote", s(32), s(40), s(90), "yellow"),
        TextItem("Tel. 600 123 456, ul. Łąkowa 5", s(24), s(700), s(30), "white"),
        TextItem("Źdźbło trawy", s(64), s(40), s(190)),
        TextItem("EXIT", s(110), s(40), s(330), "white"),
        TextItem("Gęsią jaźń", s(48), s(560), s(360), "black"),
        TextItem("Mały napis 12 px", s(12), s(40), s(600)),
    ]
