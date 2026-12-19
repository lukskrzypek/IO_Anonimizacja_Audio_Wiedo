"""Kafelkowanie detekcji: siatka, mapowanie do klatki, scalanie przebiegów i propagacja ramek.

Moduł nie zna modeli. Detektor podaje dwie funkcje: przebieg globalny (ramki w pikselach pełnej
klatki) i przebieg na wycinku (ramki w pikselach wycinka). Tu jest to, co wspólne:

- ``tile_grid`` i ``plan_tiles``: siatka kafelków o stałym boku z zakładką; kafelki brzegowe są
  przesuwane do środka klatki (zawsze pełny rozmiar, jeśli klatka jest dość duża), a klatka mniejsza
  od kafelka daje kafelek niepełny. Limit ``max_tiles_per_frame`` NIGDY nie pomija obszaru: najpierw
  zmniejsza zakładkę, potem powiększa bok kafelka (model i tak skaluje go do swojego wejścia);
- ``merge_passes``: NMS między przebiegami oraz usuwanie ramek uciętych granicą kafelka
  (leżących prawie w całości w większej ramce z innego przebiegu), czyli bez podwajania na zakładce;
- ``propagate_detections``: ramki z ostatniej pełnej klatki przenoszone do klatek pośrednich.
  To prosty zastępnik; w tygodniu 5 jego miejsce zajmie śledzenie.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
import numpy.typing as npt

from core.types import Detection
from vision.settings import TilesConfig

Frame = npt.NDArray[np.uint8]
FloatArray = npt.NDArray[np.float32]
PassFn = Callable[[Frame], tuple[FloatArray, FloatArray]]

_GROWTH = 1.25  # o ile powiększamy bok kafelka, gdy sama zakładka nie wystarcza do limitu


def nms(boxes: FloatArray, scores: FloatArray, iou_threshold: float) -> list[int]:
    """NMS na ramkach ``x1, y1, x2, y2``. Zwraca indeksy od najpewniejszej."""
    if len(boxes) == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size > 0:
        best = int(order[0])
        keep.append(best)
        rest = order[1:]
        if rest.size == 0:
            break
        inter_w = np.maximum(0.0, np.minimum(x2[best], x2[rest]) - np.maximum(x1[best], x1[rest]))
        inter_h = np.maximum(0.0, np.minimum(y2[best], y2[rest]) - np.maximum(y1[best], y1[rest]))
        inter = inter_w * inter_h
        union = areas[best] + areas[rest] - inter
        iou = np.where(union > 0, inter / np.maximum(union, 1e-9), 0.0)
        order = rest[iou <= iou_threshold]
    return keep


def tile_grid(
    width: int, height: int, tile: int, overlap: float
) -> list[tuple[int, int, int, int]]:
    """Kafelki ``(x0, y0, x1, y1)`` o boku ``tile`` z zakładką ``overlap``, pokrywają klatkę."""
    if width <= tile and height <= tile:
        return [(0, 0, width, height)]
    step = max(1, round(tile * (1.0 - overlap)))

    def starts(length: int) -> list[int]:
        if length <= tile:
            return [0]
        values = list(range(0, length - tile, step))
        values.append(length - tile)
        return values

    return [
        (x0, y0, min(x0 + tile, width), min(y0 + tile, height))
        for y0 in starts(height)
        for x0 in starts(width)
    ]


def plan_tiles(
    width: int, height: int, size: int, overlap: float, max_tiles: int
) -> tuple[list[tuple[int, int, int, int]], bool]:
    """Siatka z limitem liczby kafelków. Zwraca kafelki i flagę ``capped``.

    Gdy siatka z zadaną zakładką przekracza ``max_tiles``: zmniejszamy zakładkę (połowa, zero),
    a jeśli to za mało, powiększamy bok kafelka. Każdy wariant pokrywa całą klatkę, więc żaden
    obszar nie jest pomijany; ``capped`` jest prawdą, gdy zmieniono zakładkę albo rozmiar.
    """
    if max_tiles < 1:
        raise ValueError("max_tiles musi być >= 1.")
    overlaps = [overlap]
    for candidate in (overlap / 2.0, 0.0):
        if candidate < overlaps[-1]:
            overlaps.append(candidate)
    current = size
    while True:
        for ov in overlaps:
            tiles = tile_grid(width, height, current, ov)
            if len(tiles) <= max_tiles:
                return tiles, (current != size or ov != overlap)
        current = math.ceil(current * _GROWTH)


def _containment(inner: FloatArray, outer: FloatArray) -> FloatArray:
    """Jaka część pola ``inner`` leży wewnątrz każdej z ramek ``outer`` (wektor)."""
    inter_w = np.maximum(0.0, np.minimum(inner[2], outer[:, 2]) - np.maximum(inner[0], outer[:, 0]))
    inter_h = np.maximum(0.0, np.minimum(inner[3], outer[:, 3]) - np.maximum(inner[1], outer[:, 1]))
    area = max(float((inner[2] - inner[0]) * (inner[3] - inner[1])), 1e-9)
    return np.asarray(inter_w * inter_h / area, dtype=np.float32)


def merge_passes(
    boxes: FloatArray,
    scores: FloatArray,
    sources: npt.NDArray[np.int64],
    nms_iou: float,
    containment: float,
) -> list[int]:
    """Indeksy ramek po scaleniu przebiegów (``sources`` = numer przebiegu każdej ramki).

    1. Ramka leżąca w ``containment`` swojego pola w większej ramce z INNEGO przebiegu odpada
       (to kawałek obiektu ucięty granicą kafelka, a cały obiekt widać gdzie indziej).
    2. NMS z progiem ``nms_iou`` usuwa pozostałe duplikaty z zakładki.
    Ramki z tego samego przebiegu nie wpływają na krok 1.
    """
    count = len(boxes)
    if count == 0:
        return []
    areas = np.maximum(0.0, boxes[:, 2] - boxes[:, 0]) * np.maximum(0.0, boxes[:, 3] - boxes[:, 1])
    alive: list[int] = []
    for index in range(count):
        bigger = (sources != sources[index]) & (areas > areas[index])
        if bigger.any() and bool((_containment(boxes[index], boxes[bigger]) >= containment).any()):
            continue
        alive.append(index)
    kept = nms(boxes[alive], scores[alive], nms_iou)
    return [alive[i] for i in kept]


@dataclass(frozen=True)
class PassesResult:
    boxes: FloatArray
    scores: FloatArray
    tiles: int
    capped: bool


def run_passes(
    frame: Frame,
    cfg: TilesConfig,
    *,
    global_fn: PassFn,
    tile_fn: PassFn,
    intra_nms_iou: float,
    use_tiles: bool,
) -> PassesResult:
    """Przebieg globalny (jeśli ``global_pass`` albo bez kafelków) i kafelki, scalone.

    Bez kafelków wynik to jeden przebieg z NMS ``intra_nms_iou``, tak jak przed wprowadzeniem
    kafelków. Z kafelkami każdy przebieg ma najpierw własny NMS, potem ``merge_passes``.
    """
    height, width = frame.shape[:2]
    empty_boxes = np.zeros((0, 4), np.float32)
    empty_scores = np.zeros(0, np.float32)
    tiles: list[tuple[int, int, int, int]] = []
    capped = False
    if use_tiles:
        tiles, capped = plan_tiles(width, height, cfg.size, cfg.overlap, cfg.max_tiles_per_frame)
        if len(tiles) == 1 and cfg.global_pass:
            tiles = []  # klatka mieści się w jednym kafelku: przebieg globalny to samo pokrywa
    do_global = cfg.global_pass or not tiles
    passes: list[tuple[FloatArray, FloatArray]] = []
    if do_global:
        passes.append(global_fn(frame))
    for x0, y0, x1, y1 in tiles:
        tile_boxes, tile_scores = tile_fn(frame[y0:y1, x0:x1])
        if len(tile_boxes):
            tile_boxes = tile_boxes + np.array([x0, y0, x0, y0], np.float32)
        passes.append((tile_boxes, tile_scores))
    cleaned: list[tuple[FloatArray, FloatArray]] = []
    for boxes, scores in passes:
        keep = nms(boxes, scores, intra_nms_iou)
        cleaned.append((boxes[keep], scores[keep]))
    if len(cleaned) == 1:
        return PassesResult(cleaned[0][0], cleaned[0][1], len(tiles), capped)
    all_boxes = np.concatenate([b for b, _s in cleaned]) if cleaned else empty_boxes
    all_scores = np.concatenate([s for _b, s in cleaned]) if cleaned else empty_scores
    sources = np.concatenate(
        [np.full(len(b), n, dtype=np.int64) for n, (b, _s) in enumerate(cleaned)]
    )
    keep = merge_passes(all_boxes, all_scores, sources, cfg.nms_iou, cfg.containment)
    return PassesResult(all_boxes[keep], all_scores[keep], len(tiles), capped)


def _bbox_iou(
    left: tuple[float, float, float, float], right: tuple[float, float, float, float]
) -> float:
    inter_w = min(left[0] + left[2], right[0] + right[2]) - max(left[0], right[0])
    inter_h = min(left[1] + left[3], right[1] + right[3]) - max(left[1], right[1])
    if inter_w <= 0 or inter_h <= 0:
        return 0.0
    inter = inter_w * inter_h
    union = left[2] * left[3] + right[2] * right[3] - inter
    return inter / union if union > 0 else 0.0


def propagate_detections(
    previous: list[Detection], current: list[Detection], t_ms: int, iou_threshold: float
) -> list[Detection]:
    """Dokłada do ``current`` ramki z ostatniej pełnej klatki, których przebieg globalny nie widzi.

    Ramka poprzednia jest pomijana, gdy pokrywa się z bieżącą (IoU ≥ ``iou_threshold``): bieżąca
    ma świeższe położenie. Pozostałe są kopiowane bez ruchu (``status`` bez zmian, ``confidence``
    jak w klatce pełnej) z czasem ``t_ms`` i nowym ``id``. To zastępnik śledzenia (tydzień 5).
    """
    result = list(current)
    kind_counter = len(current)
    for item in previous:
        if item.bbox is None:
            continue
        if any(
            c.bbox is not None
            and c.type == item.type
            and _bbox_iou(item.bbox, c.bbox) >= iou_threshold
            for c in current
        ):
            continue
        result.append(
            replace(
                item,
                id=f"{item.type}_{t_ms}_{kind_counter:03d}",
                start_ms=t_ms,
                end_ms=t_ms,
            )
        )
        kind_counter += 1
    return result


def tiles_needed(cfg: TilesConfig, width: int) -> bool:
    """Czy kafelki obowiązują dla klatki o tej szerokości (profil: ``enabled`` i ``min_width``)."""
    return cfg.enabled and width >= cfg.min_width


def describe(cfg: TilesConfig) -> dict[str, Any]:
    """Parametry do logu ``perf`` i zapisu pomiarów."""
    return {
        "enabled": cfg.enabled,
        "size": cfg.size,
        "overlap": cfg.overlap,
        "global_pass": cfg.global_pass,
        "max_tiles_per_frame": cfg.max_tiles_per_frame,
        "full_every_n_frames": cfg.full_every_n_frames,
    }
