"""Porównanie wykryć z ręcznymi oznaczeniami: precision, recall, IoU ≥ 0,5.

Uruchomienie z katalogu repozytorium:

    python scripts/eval_detections.py oznaczenia.json wykrycia.json --output raport.md
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from core.errors import ValidationError  # noqa: E402
from core.types import Detection  # noqa: E402

_IOU = "Próg IoU musi być liczbą z zakresu od 0 do 1 (włącznie z 1)."
_JSON = "Plik nie jest poprawnym JSON."
_READ = "Nie udało się odczytać pliku."
_SHAPE = "Plik musi być listą detekcji albo obiektem z polem detections."
_WRITE = "Nie udało się zapisać tabeli."

_TYPE_ORDER = ("face", "plate", "text", "speech_pii", "voice")
_DEFAULT_IOU = 0.5


@dataclass(frozen=True)
class ScoreRow:
    """Jeden wiersz tabeli: liczby dla typu albo dla całego pliku (``razem``)."""

    type: str
    truths: int
    predictions: int
    hits: int
    false_positives: int
    false_negatives: int

    @property
    def precision(self) -> float:
        denominator = self.hits + self.false_positives
        return 1.0 if denominator == 0 else self.hits / denominator

    @property
    def recall(self) -> float:
        denominator = self.hits + self.false_negatives
        return 1.0 if denominator == 0 else self.hits / denominator


def bbox_iou(
    left: tuple[float, float, float, float],
    right: tuple[float, float, float, float],
) -> float:
    """IoU dwóch ramek ``[x, y, w, h]``. Brak wspólnego pola daje 0."""
    left_x2 = left[0] + left[2]
    left_y2 = left[1] + left[3]
    right_x2 = right[0] + right[2]
    right_y2 = right[1] + right[3]
    inter_w = min(left_x2, right_x2) - max(left[0], right[0])
    inter_h = min(left_y2, right_y2) - max(left[1], right[1])
    if inter_w <= 0 or inter_h <= 0:
        return 0.0
    intersection = inter_w * inter_h
    union = left[2] * left[3] + right[2] * right[3] - intersection
    if union <= 0:
        return 0.0
    return intersection / union


def temporal_iou(start_a: int, end_a: int, start_b: int, end_b: int) -> float:
    """IoU dwóch odcinków czasu w milisekundach.

    Odcinek o zerowej długości (początek równy końcowi) leżący wewnątrz drugiego
    odcinka ma IoU 1. Same stykanie się końców daje 0.
    """
    if start_a == end_a and start_b == end_b:
        return 1.0 if start_a == start_b else 0.0
    if start_a == end_a:
        return 1.0 if start_b <= start_a <= end_b else 0.0
    if start_b == end_b:
        return 1.0 if start_a <= start_b <= end_a else 0.0
    intersection = min(end_a, end_b) - max(start_a, start_b)
    if intersection <= 0:
        return 0.0
    union = max(end_a, end_b) - min(start_a, start_b)
    return intersection / union


def match_detections(
    truth: list[Detection],
    predictions: list[Detection],
    *,
    iou_threshold: float = _DEFAULT_IOU,
) -> list[tuple[int, int]]:
    """Łączy oznaczenia z wykryciami jeden do jednego.

    Para przechodzi, gdy typ jest ten sam i:
    - obie ramki są podane, odcinki czasu mają wspólne wnętrze, a IoU ramki
      jest co najmniej progiem, albo
    - obie ramki są puste (audio), a IoU czasu jest co najmniej progiem.
    Gdy ramkę ma tylko jedna strona, para odpada. Przy kilku kandydatach
    wygrywa wyższe IoU.
    """
    _check_threshold(iou_threshold)
    candidates: list[tuple[float, int, int]] = []
    for truth_index, truth_item in enumerate(truth):
        for pred_index, pred_item in enumerate(predictions):
            score = _pair_score(truth_item, pred_item, iou_threshold)
            if score is not None:
                candidates.append((score, truth_index, pred_index))
    candidates.sort(key=lambda item: item[0], reverse=True)
    used_truth: set[int] = set()
    used_pred: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _score, truth_index, pred_index in candidates:
        if truth_index in used_truth or pred_index in used_pred:
            continue
        used_truth.add(truth_index)
        used_pred.add(pred_index)
        pairs.append((truth_index, pred_index))
    return pairs


def evaluate(
    truth: list[Detection],
    predictions: list[Detection],
    *,
    iou_threshold: float = _DEFAULT_IOU,
) -> list[ScoreRow]:
    """Liczy precision i recall per typ oraz wiersz ``razem``.

    Pusty mianownik (brak wykryć albo brak oznaczeń) daje 1: niczego nie
    zgłoszono fałszywie albo niczego nie pominięto. Liczby trafień są obok.
    """
    pairs = match_detections(truth, predictions, iou_threshold=iou_threshold)
    rows: list[ScoreRow] = []
    for kind in _TYPE_ORDER:
        truth_count = sum(1 for item in truth if item.type == kind)
        pred_count = sum(1 for item in predictions if item.type == kind)
        if truth_count == 0 and pred_count == 0:
            continue
        hits = sum(1 for truth_index, _pred_index in pairs if truth[truth_index].type == kind)
        rows.append(
            ScoreRow(
                type=kind,
                truths=truth_count,
                predictions=pred_count,
                hits=hits,
                false_positives=pred_count - hits,
                false_negatives=truth_count - hits,
            )
        )
    hits_total = len(pairs)
    rows.append(
        ScoreRow(
            type="razem",
            truths=len(truth),
            predictions=len(predictions),
            hits=hits_total,
            false_positives=len(predictions) - hits_total,
            false_negatives=len(truth) - hits_total,
        )
    )
    return rows


def format_table(rows: list[ScoreRow], *, iou_threshold: float, media: str | None) -> str:
    """Tabela Markdown. Liczby ułamkowe mają kropkę."""
    lines = ["# Ewaluacja detekcji", "", f"Próg IoU: {iou_threshold:.4f}", ""]
    if media:
        lines.extend([f"Plik: {Path(media).name}", ""])
    lines.extend(
        [
            "| typ | oznaczenia | wykrycia | trafienia | fałszywe | pominięte "
            "| precision | recall |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in rows:
        lines.append(
            f"| {row.type} | {row.truths} | {row.predictions} | {row.hits} | "
            f"{row.false_positives} | {row.false_negatives} | "
            f"{row.precision:.4f} | {row.recall:.4f} |"
        )
    lines.append("")
    return "\n".join(lines)


def load_detections(path: Path) -> tuple[list[Detection], str | None]:
    """Czyta listę detekcji albo obiekt ``{"media", "detections"}``.

    ``media`` jest opcjonalne i wraca jako druga wartość. Do raportu trafia
    sama nazwa pliku, bez katalogów.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValidationError("annotations_invalid", _READ) from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValidationError("annotations_invalid", _JSON) from exc
    media: str | None = None
    items: Any = raw
    if isinstance(raw, dict):
        media_value = raw.get("media")
        if media_value is not None and not isinstance(media_value, str):
            raise ValidationError("annotations_invalid", _SHAPE)
        media = media_value
        items = raw.get("detections")
    if not isinstance(items, list):
        raise ValidationError("annotations_invalid", _SHAPE)
    return [Detection.from_dict(item) for item in items], media


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Porównuje wykrycia z oznaczeniami (precision/recall, IoU ≥ 0,5)."
    )
    parser.add_argument("truth", type=Path, help="JSON z ręcznymi oznaczeniami.")
    parser.add_argument("predictions", type=Path, help="JSON z wykryciami.")
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        help="Plik Markdown z tabelą. Bez tej opcji tabela idzie na standardowe wyjście.",
    )
    parser.add_argument(
        "--iou",
        type=float,
        default=_DEFAULT_IOU,
        help="Próg IoU (domyślnie 0,5).",
    )
    args = parser.parse_args(argv)
    try:
        _check_threshold(args.iou)
        truth, media = load_detections(args.truth)
        predictions, _pred_media = load_detections(args.predictions)
        table = format_table(
            evaluate(truth, predictions, iou_threshold=args.iou),
            iou_threshold=args.iou,
            media=media,
        )
        if args.output is None:
            print(table, end="")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(table, encoding="utf-8")
    except ValidationError as exc:
        print(exc.message_pl, file=sys.stderr)
        return 1
    except OSError:
        print(_WRITE, file=sys.stderr)
        return 1
    return 0


def _check_threshold(iou_threshold: float) -> None:
    if isinstance(iou_threshold, bool) or not isinstance(iou_threshold, (int, float)):
        raise ValidationError("annotations_invalid", _IOU)
    if not 0 < float(iou_threshold) <= 1:
        raise ValidationError("annotations_invalid", _IOU)


def _pair_score(truth: Detection, prediction: Detection, iou_threshold: float) -> float | None:
    if truth.type != prediction.type:
        return None
    time_score = temporal_iou(truth.start_ms, truth.end_ms, prediction.start_ms, prediction.end_ms)
    if time_score <= 0:
        return None
    if truth.bbox is None and prediction.bbox is None:
        return time_score if time_score >= iou_threshold else None
    if truth.bbox is None or prediction.bbox is None:
        return None
    spatial = bbox_iou(truth.bbox, prediction.bbox)
    return spatial if spatial >= iou_threshold else None


if __name__ == "__main__":
    raise SystemExit(main())
