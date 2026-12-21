"""Porównanie wykryć z ręcznymi oznaczeniami: precision, recall, IoU ≥ 0,5.

Uruchomienie z katalogu repozytorium:

    python scripts/eval_detections.py oznaczenia.json wykrycia.json --output raport.md

Zbiór publiczny zaimportowany przez `scripts/import_public_dataset.py` (osobno dev i test;
wykrycia to `<katalog>/<id>.json` albo `<katalog>/<split>/<id>.json`):

    python scripts/eval_detections.py --index data/samples/public/converted/pp4av/index.json ^
        --pred-dir wykrycia/pp4av --machine laptop-cpu --profile dev

Wynik trafia do `docs/pomiary/` (JSON + tabela Markdown); wiersz do README pomiarów dopisz ręcznie.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

_SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
_SRC = Path(__file__).resolve().parents[1] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from core.errors import ValidationError  # noqa: E402
from core.types import Detection  # noqa: E402

_IOU = "Próg IoU musi być liczbą z zakresu od 0 do 1 (włącznie z 1)."
_JSON = "Plik nie jest poprawnym JSON."
_READ = "Nie udało się odczytać pliku."
_SHAPE = "Plik musi być listą detekcji albo obiektem z polem detections."
_WRITE = "Nie udało się zapisać tabeli."

_TYPE_ORDER = ("face", "plate", "text", "speech_pii", "voice")
_DEFAULT_IOU = 0.5
_ROOT = Path(__file__).resolve().parents[1]
_POMIARY = _ROOT / "docs" / "pomiary"
_SPLIT_ORDER = ("dev", "test")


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

    @property
    def f1(self) -> float:
        total = self.precision + self.recall
        return 0.0 if total == 0 else 2 * self.precision * self.recall / total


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
    parser.add_argument("truth", type=Path, nargs="?", help="JSON z ręcznymi oznaczeniami.")
    parser.add_argument("predictions", type=Path, nargs="?", help="JSON z wykryciami.")
    parser.add_argument("--index", type=Path, help="index.json zbioru z import_public_dataset.py.")
    parser.add_argument("--pred-dir", type=Path, help="Katalog wykryć <id>.json (tryb --index).")
    parser.add_argument(
        "--pred-jsonl", type=Path, help="JSONL z run_detectors.py (strojenie progu ufności)."
    )
    parser.add_argument("--thresholds", help="Progi ufności po przecinku (tryb --pred-jsonl).")
    parser.add_argument(
        "--group-threshold",
        type=float,
        help="Jeden próg dla tabel podgrup (zamiast wybranego na dev).",
    )
    parser.add_argument("--max-groups", type=int, default=12, help="Maks. podgrup w tabelach.")
    parser.add_argument("--machine", choices=["laptop-cpu", "rtx3060ti"], help="Tryb --index.")
    parser.add_argument(
        "--profile",
        choices=["dev", "gpu"],
        help="Tryb --index. Przy --pred-jsonl profil bierze się z `_meta` pliku wyników "
        "(faktycznie użyty); to pole służy tylko dla --pred-dir.",
    )
    parser.add_argument(
        "--measure-dir", type=Path, default=_POMIARY, help="Gdzie zapisać pomiar (tryb --index)."
    )
    parser.add_argument(
        "--force-measurement",
        action="store_true",
        help="Zapisz pomiar także dla podzbioru debugowego (--limit).",
    )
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
    parser.add_argument(
        "--protocol",
        action="store_true",
        help="Protokół pomiaru (z --index i --pred-jsonl): IoU, pokrycie, rozmiary, Wilson.",
    )
    parser.add_argument(
        "--coverage-min",
        type=float,
        default=_DEFAULT_COVERAGE,
        help="Pokrycie: GT trafione, gdy wykrycia pokrywają co najmniej tę część pola (0,5).",
    )
    parser.add_argument(
        "--min-height-px",
        default=",".join(f"{v:g}" for v in _DEFAULT_MIN_HEIGHTS),
        help="Minimalne wysokości ramek w px, po przecinku; osobny raport dla każdej (24,48).",
    )
    parser.add_argument(
        "--min-conf",
        type=float,
        default=_DEFAULT_PROTOCOL_CONF,
        help="Próg ufności wykryć w trybie --protocol (0,5).",
    )
    parser.add_argument("--tag", help="Dopisek do nazwy plików pomiaru (tryb --protocol).")
    args = parser.parse_args(argv)
    from measure_common import emit_actual_profile, install_probes

    install_probes()
    emit_actual_profile(args.profile or "nieznany")
    if args.index is not None and args.protocol:
        return _main_protocol(args, parser)
    if args.index is not None:
        return _main_dataset(args, parser)
    if args.truth is None or args.predictions is None:
        parser.error("podaj oznaczenia i wykrycia albo --index z --pred-dir")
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
            args.output.write_text(table, encoding="utf-8", newline="\n")
    except ValidationError as exc:
        print(exc.message_pl, file=sys.stderr)
        return 1
    except OSError:
        print(_WRITE, file=sys.stderr)
        return 1
    return 0


# --- zbiór publiczny: osobno dev i test --------------------------------------------


@dataclass
class SplitReport:
    """Wyniki jednego splitu: liczność i wiersze tabeli (tylko typy oznaczane w zbiorze)."""

    split: str
    images: int
    truth_objects: dict[str, int]
    rows: list[ScoreRow]
    images_without_predictions: int


def _load_index(path: Path) -> dict[str, Any]:
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValidationError("annotations_invalid", "Nie udało się odczytać index.json.") from exc
    if not isinstance(index, dict) or not isinstance(index.get("images"), list):
        raise ValidationError("annotations_invalid", "index.json ma nieoczekiwany układ.")
    return index


def _sum_rows(kinds: list[str], per_image: list[list[ScoreRow]]) -> list[ScoreRow]:
    rows: list[ScoreRow] = []
    for kind in [*kinds, "razem"]:
        found = [row for image_rows in per_image for row in image_rows if row.type == kind]
        rows.append(
            ScoreRow(
                type=kind,
                truths=sum(r.truths for r in found),
                predictions=sum(r.predictions for r in found),
                hits=sum(r.hits for r in found),
                false_positives=sum(r.false_positives for r in found),
                false_negatives=sum(r.false_negatives for r in found),
            )
        )
    return rows


def _find_prediction(pred_dir: Path, split: str, image_id: str) -> Path | None:
    for candidate in (pred_dir / split / f"{image_id}.json", pred_dir / f"{image_id}.json"):
        if candidate.is_file():
            return candidate
    return None


def evaluate_dataset(
    index_path: Path, pred_dir: Path, *, iou_threshold: float = _DEFAULT_IOU
) -> list[SplitReport]:
    """Ocena zbioru zaimportowanego przez ``import_public_dataset.py``, osobno dla splitów.

    Dopasowanie jest robione w obrębie jednego obrazu, a liczniki są sumowane (micro). Oceniane
    są tylko typy, które zbiór oznacza (np. WIDER: ``face``): wykrycia innych typów są pomijane,
    bo nie ma do czego ich porównać. Brak pliku wykryć dla obrazu liczy się jako brak wykryć
    i jest raportowany osobno.
    """
    _check_threshold(iou_threshold)
    index = _load_index(index_path)
    kinds = [k for k in _TYPE_ORDER if k in index.get("types", [])]
    by_split: dict[str, list[dict[str, Any]]] = {}
    for item in index["images"]:
        by_split.setdefault(item["split"], []).append(item)
    ordered = [s for s in _SPLIT_ORDER if s in by_split] + sorted(
        s for s in by_split if s not in _SPLIT_ORDER
    )
    reports: list[SplitReport] = []
    for split in ordered:
        per_image: list[list[ScoreRow]] = []
        truth_objects = dict.fromkeys(kinds, 0)
        missing = 0
        for item in by_split[split]:
            truth_path = index_path.parent / "annotations" / split / f"{item['id']}.json"
            truth, _media = load_detections(truth_path)
            pred_path = _find_prediction(pred_dir, split, item["id"])
            predictions: list[Detection] = []
            if pred_path is None:
                missing += 1
            else:
                predictions, _pred_media = load_detections(pred_path)
            truth = [d for d in truth if d.type in kinds]
            predictions = [d for d in predictions if d.type in kinds]
            for det in truth:
                truth_objects[det.type] += 1
            rows = {r.type: r for r in evaluate(truth, predictions, iou_threshold=iou_threshold)}
            per_image.append([rows.get(k, ScoreRow(k, 0, 0, 0, 0, 0)) for k in [*kinds, "razem"]])
        reports.append(
            SplitReport(
                split=split,
                images=len(by_split[split]),
                truth_objects=truth_objects,
                rows=_sum_rows(kinds, per_image),
                images_without_predictions=missing,
            )
        )
    return reports


def format_dataset_report(
    index: dict[str, Any], reports: list[SplitReport], *, iou_threshold: float
) -> str:
    lines = [
        f"# Ewaluacja zbioru: {index.get('dataset', '?')}",
        "",
        f"Próg IoU: {iou_threshold:.4f}. Typy oceniane: {', '.join(index.get('types', []))}.",
    ]
    if index.get("limit") is not None:
        lines.append(f"PODZBIÓR DEBUGOWY (--limit {index['limit']}): nie jest pomiarem.")
    lines.append("")
    for report in reports:
        objs = ", ".join(f"{k}={v}" for k, v in report.truth_objects.items())
        lines.extend(
            [
                f"## {report.split}",
                "",
                f"Obrazy: {report.images}. Oznaczone obiekty: {objs}. "
                f"Obrazy bez pliku wykryć: {report.images_without_predictions}.",
                "",
                "| typ | oznaczenia | wykrycia | trafienia | fałszywe | pominięte "
                "| precision | recall |",
                "|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for row in report.rows:
            lines.append(
                f"| {row.type} | {row.truths} | {row.predictions} | {row.hits} | "
                f"{row.false_positives} | {row.false_negatives} | "
                f"{row.precision:.4f} | {row.recall:.4f} |"
            )
        lines.append("")
    return "\n".join(lines)


def _commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            cwd=_ROOT,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return out.stdout.strip() or "nieznany"
    except OSError:
        return "nieznany"


def measurement_record(
    index: dict[str, Any],
    reports: list[SplitReport],
    *,
    iou_threshold: float,
    machine: str,
    profile: str,
) -> dict[str, Any]:
    """Rekord do ``docs/pomiary/`` (pola jak w pozostałych pomiarach)."""
    wynik = {
        report.split: {
            "obrazy": report.images,
            "obrazy_bez_pliku_wykryc": report.images_without_predictions,
            "obiekty_oznaczone": report.truth_objects,
            "wiersze": [
                {
                    "typ": r.type,
                    "oznaczenia": r.truths,
                    "wykrycia": r.predictions,
                    "trafienia": r.hits,
                    "falszywe": r.false_positives,
                    "pominiete": r.false_negatives,
                    "precision": round(r.precision, 4),
                    "recall": round(r.recall, 4),
                }
                for r in report.rows
            ],
        }
        for report in reports
    }
    return {
        "data": date.today().isoformat(),
        "maszyna": machine,
        "profil": profile,
        "commit": _commit(),
        "probka": (
            f"zbior publiczny {index.get('dataset')}, podzial dev/test (ziarno "
            f"{index.get('seed')}), obrazy jako 1-klatkowe klipy"
        ),
        "metryka": f"precision i recall, IoU >= {iou_threshold}, osobno dev i test",
        "wynik": wynik,
        "liczebnosc_proby": {r.split: r.images for r in reports},
        "uwagi": "oceniane tylko typy oznaczane w zbiorze; wykrycia innych typow pominiete",
    }


# --- wyniki JSONL z run_detectors.py: strojenie progu ufności -----------------------

DEFAULT_THRESHOLDS = (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8)


@dataclass
class JsonlResults:
    """Wykrycia z pliku JSONL (jeden wiersz na obraz) z niskim progiem ufności."""

    meta: dict[str, Any] | None
    predictions: dict[str, list[Detection]]
    errors: set[str]
    ms_by: dict[str, dict[str, float]]
    bad_lines: int


def load_jsonl_results(path: Path) -> JsonlResults:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ValidationError("annotations_invalid", _READ) from exc
    result = JsonlResults(None, {}, set(), {}, 0)
    for line in lines:
        try:
            row = json.loads(line)
            if "_meta" in row:
                result.meta = row["_meta"]
                continue
            dets = [
                Detection(
                    id=f"p{n:04d}",
                    type=item["type"],
                    start_ms=0,
                    end_ms=40,
                    bbox=tuple(float(v) for v in item["bbox"]),  # type: ignore[arg-type]
                    track_id=None,
                    confidence=float(item["confidence"]),
                    label=None,
                    status="auto",
                )
                for n, item in enumerate(row["detections"])
            ]
            result.predictions[row["id"]] = dets
            if row.get("error"):
                result.errors.add(row["id"])
            result.ms_by[row["id"]] = dict(row.get("ms_by", {}))
        except (ValueError, KeyError, TypeError, ValidationError):
            result.bad_lines += 1
    return result


@dataclass
class GroupResult:
    group: str
    images: int
    truth_objects: dict[str, int]
    rows: list[ScoreRow]  # po jednym wierszu na typ, przy wybranym progu


@dataclass
class SweepSplit:
    split: str
    images: int  # ocenione (mają wiersz w JSONL)
    images_in_index: int
    errors: int
    truth_objects: dict[str, int]
    table: dict[float, list[ScoreRow]]  # próg -> wiersze: typy + razem
    timing_ms: dict[str, dict[str, float]]  # typ -> {mean, median}
    groups: list[GroupResult]


def _empty(kind: str) -> ScoreRow:
    return ScoreRow(kind, 0, 0, 0, 0, 0)


def _add_rows(kind: str, rows: list[ScoreRow]) -> ScoreRow:
    return ScoreRow(
        type=kind,
        truths=sum(r.truths for r in rows),
        predictions=sum(r.predictions for r in rows),
        hits=sum(r.hits for r in rows),
        false_positives=sum(r.false_positives for r in rows),
        false_negatives=sum(r.false_negatives for r in rows),
    )


def choose_thresholds(dev: SweepSplit, kinds: list[str]) -> dict[str, float]:
    """Próg o najwyższym F1 na `dev` dla każdego typu (remis: niższy próg = wyższy recall)."""
    chosen: dict[str, float] = {}
    for kind in kinds:
        best: tuple[float, float] | None = None
        for thr in sorted(dev.table):
            row = next(r for r in dev.table[thr] if r.type == kind)
            if row.truths == 0:
                continue
            if best is None or row.f1 > best[0] + 1e-12:
                best = (row.f1, thr)
        if best is not None:
            chosen[kind] = best[1]
    return chosen


def evaluate_sweep(
    index_path: Path,
    results: JsonlResults,
    thresholds: tuple[float, ...] = DEFAULT_THRESHOLDS,
    *,
    iou_threshold: float = _DEFAULT_IOU,
    group_threshold: float | None = None,
    max_groups: int = 12,
) -> tuple[list[SweepSplit], dict[str, float]]:
    """Tabela próg -> recall/precision osobno dla dev i test, per typ i per podgrupa.

    Oceniane są obrazy, które mają wiersz w JSONL (reszta indeksu jest tylko policzona).
    Próg do tabel podgrup wybiera się na `dev` (maks. F1 per typ), a potem stosuje na każdym
    splicie bez ponownego strojenia; `group_threshold` narzuca jeden próg dla wszystkich typów.
    """
    _check_threshold(iou_threshold)
    index = _load_index(index_path)
    kinds = [k for k in _TYPE_ORDER if k in index.get("types", [])]
    thrs = tuple(sorted({*thresholds, *([group_threshold] if group_threshold else [])}))
    by_split: dict[str, list[dict[str, Any]]] = {}
    for item in index["images"]:
        by_split.setdefault(item["split"], []).append(item)
    ordered = [s for s in _SPLIT_ORDER if s in by_split] + sorted(
        s for s in by_split if s not in _SPLIT_ORDER
    )
    cells: dict[str, list[tuple[dict[str, Any], dict[str, dict[float, ScoreRow]]]]] = {}
    for split in ordered:
        cells[split] = []
        for item in by_split[split]:
            if item["id"] not in results.predictions:
                continue
            truth, _media = load_detections(
                index_path.parent / "annotations" / split / f"{item['id']}.json"
            )
            predictions = results.predictions[item["id"]]
            per_kind: dict[str, dict[float, ScoreRow]] = {}
            for kind in kinds:
                truth_k = [d for d in truth if d.type == kind]
                per_kind[kind] = {}
                for thr in thrs:
                    preds_k = [d for d in predictions if d.type == kind and d.confidence >= thr]
                    rows = evaluate(truth_k, preds_k, iou_threshold=iou_threshold)
                    per_kind[kind][thr] = next((r for r in rows if r.type == kind), _empty(kind))
            cells[split].append((item, per_kind))

    def build(split: str, chosen: dict[str, float] | None) -> SweepSplit:
        entries = cells[split]
        table: dict[float, list[ScoreRow]] = {}
        for thr in thrs:
            kind_rows = [_add_rows(k, [c[k][thr] for _i, c in entries]) for k in kinds]
            table[thr] = [*kind_rows, _add_rows("razem", kind_rows)]
        timing: dict[str, dict[str, float]] = {}
        for kind in kinds:
            values = sorted(
                results.ms_by.get(item["id"], {}).get(kind, 0.0)
                for item, _c in entries
                if item["id"] not in results.errors
            )
            if values:
                mid = values[len(values) // 2]
                timing[kind] = {"mean": sum(values) / len(values), "median": mid}
        groups: list[GroupResult] = []
        names = sorted({item["group"] for item, _c in entries})
        if chosen and len(names) <= max_groups:
            for name in names:
                members = [(i, c) for i, c in entries if i["group"] == name]
                rows = [
                    _add_rows(k, [c[k][chosen[k]] for _i, c in members])
                    for k in kinds
                    if k in chosen
                ]
                truth_obj = {r.type: r.truths for r in rows}
                groups.append(GroupResult(name, len(members), truth_obj, rows))
        truth_total = {k: next(r for r in table[thrs[0]] if r.type == k).truths for k in kinds}
        return SweepSplit(
            split=split,
            images=len(entries),
            images_in_index=len(by_split[split]),
            errors=sum(1 for i, _c in entries if i["id"] in results.errors),
            truth_objects=truth_total,
            table=table,
            timing_ms=timing,
            groups=groups,
        )

    chosen_map: dict[str, float] = {}
    if group_threshold is not None:
        chosen_map = dict.fromkeys(kinds, group_threshold)
    elif "dev" in cells and cells["dev"]:
        chosen_map = choose_thresholds(build("dev", None), kinds)
    splits = [build(s, chosen_map or None) for s in ordered if cells[s]]
    return splits, chosen_map


def format_sweep_report(
    index: dict[str, Any],
    splits: list[SweepSplit],
    chosen: dict[str, float],
    *,
    iou_threshold: float,
    meta: dict[str, Any] | None,
    group_threshold: float | None,
) -> str:
    lines = [
        f"# Ewaluacja zbioru {index.get('dataset', '?')}: strojenie progu ufności",
        "",
        f"Próg IoU: {iou_threshold:.4f}. Typy oceniane: {', '.join(index.get('types', []))}.",
    ]
    if meta:
        lines.append(
            f"Przebieg: profil {meta.get('profile')}, "
            f"detektory {','.join(meta.get('detectors', []))}, "
            f"próg wejściowy {meta.get('min_conf')}."
        )
    if chosen:
        how = (
            f"narzucony {group_threshold}"
            if group_threshold is not None
            else "wybrany na `dev` (maks. F1 per typ), bez strojenia na `test`"
        )
        lines.append("Próg do tabel podgrup: " + ", ".join(f"{k}={v}" for k, v in chosen.items()))
        lines.append(f"({how}).")
    lines.append("")
    for report in splits:
        objs = ", ".join(f"{k}={v}" for k, v in report.truth_objects.items())
        lines.extend(
            [
                f"## {report.split}",
                "",
                f"Obrazy ocenione: {report.images} z {report.images_in_index} w indeksie "
                f"(błędy odczytu: {report.errors}). Oznaczone obiekty: {objs}.",
            ]
        )
        for kind, stat in report.timing_ms.items():
            lines.append(
                f"Czas detekcji `{kind}`: średnio {stat['mean']:.0f} ms, mediana "
                f"{stat['median']:.0f} ms na obraz."
            )
        lines.extend(
            [
                "",
                "| próg | typ | oznaczenia | wykrycia | trafienia | fałszywe | pominięte "
                "| precision | recall | F1 |",
                "|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for thr in sorted(report.table):
            for row in report.table[thr]:
                lines.append(
                    f"| {thr:g} | {row.type} | {row.truths} | {row.predictions} | {row.hits} | "
                    f"{row.false_positives} | {row.false_negatives} | "
                    f"{row.precision:.4f} | {row.recall:.4f} | {row.f1:.4f} |"
                )
        if report.groups:
            lines.extend(
                [
                    "",
                    f"### {report.split}: podgrupy przy wybranym progu",
                    "",
                    "| podgrupa | obrazy | typ | próg | oznaczenia | wykrycia | trafienia "
                    "| fałszywe | pominięte | precision | recall |",
                    "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|",
                ]
            )
            for group in report.groups:
                for row in group.rows:
                    lines.append(
                        f"| {group.group} | {group.images} | {row.type} | {chosen[row.type]:g} | "
                        f"{row.truths} | {row.predictions} | {row.hits} | {row.false_positives} | "
                        f"{row.false_negatives} | {row.precision:.4f} | {row.recall:.4f} |"
                    )
        lines.append("")
    return "\n".join(lines)


def sweep_record(
    index: dict[str, Any],
    splits: list[SweepSplit],
    chosen: dict[str, float],
    results: JsonlResults,
    *,
    iou_threshold: float,
    machine: str,
    profile: str,
) -> dict[str, Any]:
    def row_dict(r: ScoreRow) -> dict[str, Any]:
        return {
            "typ": r.type,
            "oznaczenia": r.truths,
            "wykrycia": r.predictions,
            "trafienia": r.hits,
            "falszywe": r.false_positives,
            "pominiete": r.false_negatives,
            "precision": round(r.precision, 4),
            "recall": round(r.recall, 4),
            "f1": round(r.f1, 4),
        }

    wynik = {
        s.split: {
            "obrazy_ocenione": s.images,
            "obrazy_w_indeksie": s.images_in_index,
            "bledy_odczytu": s.errors,
            "obiekty_oznaczone": s.truth_objects,
            "czas_ms_na_obraz": {
                k: {m: round(v, 1) for m, v in stat.items()} for k, stat in s.timing_ms.items()
            },
            "progi": {f"{thr:g}": [row_dict(r) for r in rows] for thr, rows in s.table.items()},
            "podgrupy_przy_wybranym_progu": {
                g.group: {"obrazy": g.images, "wiersze": [row_dict(r) for r in g.rows]}
                for g in s.groups
            },
        }
        for s in splits
    }
    return {
        "data": date.today().isoformat(),
        "maszyna": machine,
        "profil": profile,
        "commit": _commit(),
        "probka": (
            f"zbior publiczny {index.get('dataset')}, podzial dev/test "
            f"(ziarno {index.get('seed')}), "
            f"obrazy jako 1-klatkowe klipy; przebieg: {results.meta}"
        ),
        "metryka": (
            f"precision i recall dla IoU >= {iou_threshold} w funkcji progu ufnosci, "
            "osobno dev i test, per typ i per podgrupa"
        ),
        "wynik": wynik,
        "progi_wybrane_na_dev": chosen,
        "liczebnosc_proby": {s.split: s.images for s in splits},
        "uwagi": (
            "prog do tabel podgrup wybrany na dev (maks. F1), test bez strojenia; "
            "oceniane tylko typy oznaczane w zbiorze"
        ),
    }


UNKNOWN_PROFILE = "nieznany"


def resolve_profile(meta: dict[str, Any] | None, declared: str | None) -> str:
    """Profil do pola `profil` pomiaru: faktycznie użyty (z `_meta` wyników), nie z domyślnej flagi.

    Gdy `--profile` jest podany i różni się od `_meta`, wygrywa `_meta` (ostrzeżenie na stderr).
    Bez `_meta` zostaje flaga, a bez flagi ``nieznany``.
    """
    used = meta.get("profile") if meta else None
    if isinstance(used, str) and used:
        if declared and declared != used:
            print(
                f"Uwaga: --profile {declared} różni się od profilu z pliku wyników ({used}); "
                f"zapisuję {used}.",
                file=sys.stderr,
            )
        return used
    return declared or UNKNOWN_PROFILE


def _main_sweep(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.machine is None:
        parser.error("tryb --pred-jsonl wymaga --machine")
    try:
        _check_threshold(args.iou)
        index = _load_index(args.index)
        results = load_jsonl_results(args.pred_jsonl)
        thresholds = (
            tuple(float(v) for v in args.thresholds.split(","))
            if args.thresholds
            else DEFAULT_THRESHOLDS
        )
        splits, chosen = evaluate_sweep(
            args.index,
            results,
            thresholds,
            iou_threshold=args.iou,
            group_threshold=args.group_threshold,
            max_groups=args.max_groups,
        )
        if not splits:
            print("Brak obrazów z indeksu w pliku wyników.", file=sys.stderr)
            return 1
        table = format_sweep_report(
            index,
            splits,
            chosen,
            iou_threshold=args.iou,
            meta=results.meta,
            group_threshold=args.group_threshold,
        )
        print(table, end="")
        if results.bad_lines:
            print(f"Uwaga: pominięto {results.bad_lines} uszkodzonych wierszy JSONL.")
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(table, encoding="utf-8", newline="\n")
        complete = all(s.images == s.images_in_index for s in splits)
        if (index.get("limit") is not None or not complete) and not args.force_measurement:
            print(
                "Niepełny przebieg lub podzbiór debugowy: pomiaru nie zapisano "
                "(użyj --force-measurement)."
            )
            return 0
        record = sweep_record(
            index,
            splits,
            chosen,
            results,
            iou_threshold=args.iou,
            machine=args.machine,
            profile=resolve_profile(results.meta, args.profile),
        )
        args.measure_dir.mkdir(parents=True, exist_ok=True)
        tag = f"_{args.tag}" if args.tag else ""
        base = args.measure_dir / f"{record['data']}_{args.machine}_{index['dataset']}_progi{tag}"
        base.with_suffix(".json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        base.with_suffix(".md").write_text(table, encoding="utf-8", newline="\n")
        print(f"Zapisano pomiar: {base.name}.json i .md w {args.measure_dir.name}/")
    except ValidationError as exc:
        print(exc.message_pl, file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"{_WRITE} ({type(exc).__name__})", file=sys.stderr)
        return 1
    return 0


def _main_dataset(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.pred_jsonl is not None:
        return _main_sweep(args, parser)
    if args.pred_dir is None or args.machine is None:
        parser.error("tryb --index wymaga --pred-dir (albo --pred-jsonl) i --machine")
    try:
        _check_threshold(args.iou)
        index = _load_index(args.index)
        reports = evaluate_dataset(args.index, args.pred_dir, iou_threshold=args.iou)
        table = format_dataset_report(index, reports, iou_threshold=args.iou)
        print(table, end="")
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(table, encoding="utf-8", newline="\n")
        if index.get("limit") is not None and not args.force_measurement:
            print("Podzbiór debugowy: pomiaru nie zapisano (użyj --force-measurement).")
            return 0
        record = measurement_record(
            index,
            reports,
            iou_threshold=args.iou,
            machine=args.machine,
            profile=args.profile or UNKNOWN_PROFILE,
        )
        args.measure_dir.mkdir(parents=True, exist_ok=True)
        base = args.measure_dir / f"{record['data']}_{args.machine}_{index['dataset']}_ewaluacja"
        base.with_suffix(".json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        base.with_suffix(".md").write_text(table, encoding="utf-8", newline="\n")
        print(f"Zapisano pomiar: {base.name}.json i .md w {args.measure_dir.name}/")
    except ValidationError as exc:
        print(exc.message_pl, file=sys.stderr)
        return 1
    except OSError:
        print(_WRITE, file=sys.stderr)
        return 1
    return 0


# --- protokół pomiaru (docs/zbior_testowy.md, „Protokół pomiaru”) ---------------------

_Z95 = 1.959963984540054
_DEFAULT_COVERAGE = 0.5
_DEFAULT_PROTOCOL_CONF = 0.5
_DEFAULT_MIN_HEIGHTS = (24.0, 48.0)
_BUCKET_EDGES = (12.0, 24.0, 48.0, 96.0)
_ALL_SIZES = "wszystkie rozmiary (drugorzędny)"
_EXCLUDED_GROUPS = ("fisheye",)
METRICS = ("recall_iou", "precision_iou", "recall_pokrycie")


def wilson_interval(successes: int, total: int, z: float = _Z95) -> tuple[float, float]:
    """95% przedział ufności Wilsona dla proporcji. Dla ``total == 0``: (0, 1) (brak informacji)."""
    if total < 0 or successes < 0 or successes > total:
        raise ValueError("successes musi mieścić się w 0..total")
    if total == 0:
        return 0.0, 1.0
    p = successes / total
    z2 = z * z
    denom = 1 + z2 / total
    center = (p + z2 / (2 * total)) / denom
    half = z * ((p * (1 - p) / total + z2 / (4 * total * total)) ** 0.5) / denom
    low = 0.0 if successes == 0 else max(0.0, center - half)
    high = 1.0 if successes == total else min(1.0, center + half)
    return low, high


def coverage_fraction(
    truth_box: tuple[float, float, float, float],
    boxes: list[tuple[float, float, float, float]],
) -> float:
    """Jaka część pola ``truth_box`` jest zakryta sumą ramek ``boxes`` (zakładki liczone raz)."""
    tx1, ty1 = truth_box[0], truth_box[1]
    tx2, ty2 = tx1 + truth_box[2], ty1 + truth_box[3]
    area = truth_box[2] * truth_box[3]
    if area <= 0:
        return 0.0
    clipped: list[tuple[float, float, float, float]] = []
    for x, y, w, h in boxes:
        x1, y1, x2, y2 = max(x, tx1), max(y, ty1), min(x + w, tx2), min(y + h, ty2)
        if x2 > x1 and y2 > y1:
            clipped.append((x1, y1, x2, y2))
    if not clipped:
        return 0.0
    xs = sorted({c[0] for c in clipped} | {c[2] for c in clipped})
    covered = 0.0
    for left, right in zip(xs, xs[1:], strict=False):
        spans = sorted((c[1], c[3]) for c in clipped if c[0] <= left and c[2] >= right)
        length = 0.0
        end = float("-inf")
        for y1, y2 in spans:
            if y2 <= end:
                continue
            length += y2 - max(y1, end)
            end = y2
        covered += (right - left) * length
    return min(1.0, covered / area)


@dataclass(frozen=True)
class TruthObject:
    kind: str
    height_px: float
    iou_hit: bool
    coverage: float


@dataclass(frozen=True)
class PredObject:
    kind: str
    height_px: float
    matched: bool


def protocol_objects(
    truth: list[Detection],
    predictions: list[Detection],
    image_height: float,
    *,
    iou_threshold: float = _DEFAULT_IOU,
) -> tuple[list[TruthObject], list[PredObject]]:
    """Cechy obiektów jednego obrazu: trafienie IoU, pokrycie i wysokość w pikselach.

    Dopasowanie IoU (1:1) robi się na wszystkich obiektach, a filtr rozmiaru stosuje się dopiero
    przy zliczaniu, żeby ucięcie małych obiektów nie zmieniało par. Pokrycie: ułamek pola GT
    zakryty sumą wykryć tego samego typu. Obiekty bez ramki (audio) są pomijane.
    """
    pairs = match_detections(truth, predictions, iou_threshold=iou_threshold)
    hit_truth = {t for t, _p in pairs}
    hit_pred = {p for _t, p in pairs}
    truth_objects: list[TruthObject] = []
    for index, item in enumerate(truth):
        if item.bbox is None:
            continue
        same = [p.bbox for p in predictions if p.type == item.type and p.bbox is not None]
        truth_objects.append(
            TruthObject(
                item.type,
                item.bbox[3] * image_height,
                index in hit_truth,
                coverage_fraction(item.bbox, same),
            )
        )
    pred_objects = [
        PredObject(item.type, item.bbox[3] * image_height, index in hit_pred)
        for index, item in enumerate(predictions)
        if item.bbox is not None
    ]
    return truth_objects, pred_objects


@dataclass(frozen=True)
class SizeSlice:
    name: str
    low: float
    high: float | None  # wykluczone; None = bez górnej granicy
    kind: str  # "wszystkie" | "prog" | "koszyk"

    def contains(self, height_px: float) -> bool:
        return height_px >= self.low and (self.high is None or height_px < self.high)


def build_slices(min_heights: tuple[float, ...]) -> list[SizeSlice]:
    """Wszystkie rozmiary (drugorzędny), progi ``--min-height-px`` i koszyki rozmiaru."""
    slices = [SizeSlice(_ALL_SIZES, 0.0, None, "wszystkie")]
    for value in sorted(set(min_heights)):
        slices.append(SizeSlice(f"wysokość ≥ {value:g} px", value, None, "prog"))
    edges = _BUCKET_EDGES
    slices.append(SizeSlice(f"< {edges[0]:g} px", 0.0, edges[0], "koszyk"))
    for low, high in zip(edges, edges[1:], strict=False):
        slices.append(SizeSlice(f"{low:g}–{high:g} px", low, high, "koszyk"))
    slices.append(SizeSlice(f"≥ {edges[-1]:g} px", edges[-1], None, "koszyk"))
    return slices


def _cell(successes: int, total: int) -> dict[str, Any]:
    low, high = wilson_interval(successes, total)
    return {
        "k": successes,
        "n": total,
        "wartosc": None if total == 0 else round(successes / total, 4),
        "ci95_dol": None if total == 0 else round(low, 4),
        "ci95_gora": None if total == 0 else round(high, 4),
    }


def protocol_cells(
    truths: list[TruthObject],
    preds: list[PredObject],
    size_slice: SizeSlice,
    *,
    coverage_min: float,
) -> dict[str, dict[str, Any]]:
    """Trzy metryki dla jednego typu i jednego przekroju rozmiaru."""
    truth_in = [t for t in truths if size_slice.contains(t.height_px)]
    pred_in = [p for p in preds if size_slice.contains(p.height_px)]
    return {
        "recall_iou": _cell(sum(t.iou_hit for t in truth_in), len(truth_in)),
        "precision_iou": _cell(sum(p.matched for p in pred_in), len(pred_in)),
        "recall_pokrycie": _cell(sum(t.coverage >= coverage_min for t in truth_in), len(truth_in)),
    }


@dataclass
class ProtocolScope:
    scope: str
    images: int
    truths: dict[str, list[TruthObject]]
    preds: dict[str, list[PredObject]]


def evaluate_protocol(
    index_path: Path,
    results: JsonlResults,
    *,
    min_conf: float = _DEFAULT_PROTOCOL_CONF,
    iou_threshold: float = _DEFAULT_IOU,
) -> tuple[list[ProtocolScope], dict[str, int]]:
    """Zbiera obiekty z obrazów obecnych w JSONL, osobno dla splitów i łącznie.

    Wyłączone: grupy z ``_EXCLUDED_GROUPS`` (fisheye) oraz obrazy z błędem odczytu.
    Zwraca też liczniki pominięć.
    """
    _check_threshold(iou_threshold)
    index = _load_index(index_path)
    kinds = [k for k in _TYPE_ORDER if k in index.get("types", [])]
    order: list[str] = []
    per: dict[str, ProtocolScope] = {}
    skipped = {"fisheye": 0, "blad_odczytu": 0, "bez_wiersza_w_jsonl": 0}
    for item in index["images"]:
        if item["group"] in _EXCLUDED_GROUPS or item["split"] in _EXCLUDED_GROUPS:
            skipped["fisheye"] += 1
            continue
        if item["id"] not in results.predictions:
            skipped["bez_wiersza_w_jsonl"] += 1
            continue
        if item["id"] in results.errors:
            skipped["blad_odczytu"] += 1
            continue
        truth, _media = load_detections(
            index_path.parent / "annotations" / item["split"] / f"{item['id']}.json"
        )
        truth = [d for d in truth if d.type in kinds]
        preds = [
            d
            for d in results.predictions[item["id"]]
            if d.type in kinds and d.confidence >= min_conf
        ]
        t_objs, p_objs = protocol_objects(
            truth, preds, float(item["height"]), iou_threshold=iou_threshold
        )
        if item["split"] not in per:
            order.append(item["split"])
            per[item["split"]] = ProtocolScope(
                item["split"], 0, {k: [] for k in kinds}, {k: [] for k in kinds}
            )
        scope = per[item["split"]]
        scope.images += 1
        for t_obj in t_objs:
            scope.truths[t_obj.kind].append(t_obj)
        for p_obj in p_objs:
            scope.preds[p_obj.kind].append(p_obj)
    ordered = [s for s in _SPLIT_ORDER if s in per] + sorted(
        s for s in per if s not in _SPLIT_ORDER
    )
    scopes = [per[s] for s in ordered]
    if len(scopes) > 1:
        scopes.append(
            ProtocolScope(
                "razem",
                sum(s.images for s in scopes),
                {k: [o for s in scopes for o in s.truths[k]] for k in kinds},
                {k: [o for s in scopes for o in s.preds[k]] for k in kinds},
            )
        )
    return scopes, skipped


def protocol_result(
    scopes: list[ProtocolScope], slices: list[SizeSlice], *, coverage_min: float
) -> dict[str, Any]:
    """Wynik: ``scope -> typ -> przekrój rozmiaru -> metryka -> komórka``."""
    return {
        s.scope: {
            "obrazy": s.images,
            "typy": {
                kind: {
                    sl.name: protocol_cells(
                        s.truths[kind], s.preds[kind], sl, coverage_min=coverage_min
                    )
                    for sl in slices
                }
                for kind in s.truths
            },
        }
        for s in scopes
    }


def _fmt_cell(cell: dict[str, Any]) -> str:
    if cell["n"] == 0:
        return "n/d (0)"
    return (
        f"{cell['wartosc'] * 100:.1f}% [{cell['ci95_dol'] * 100:.1f}–"
        f"{cell['ci95_gora'] * 100:.1f}] ({cell['k']}/{cell['n']})"
    )


def format_protocol_report(
    index: dict[str, Any],
    result: dict[str, Any],
    skipped: dict[str, int],
    *,
    min_conf: float,
    iou_threshold: float,
    coverage_min: float,
    meta: dict[str, Any] | None,
) -> str:
    lines = [
        f"# Protokół pomiaru: {index.get('dataset', '?')}",
        "",
        f"Próg ufności wykryć: {min_conf:g}. IoU ≥ {iou_threshold:g}. "
        "Pokrycie: GT trafione, gdy wykrycia "
        f"tego samego typu zakrywają ≥ {coverage_min * 100:.0f}% jego pola. "
        "Komórka: wartość [95% przedział Wilsona] (trafienia/liczność).",
        "Rozmiar = wysokość ramki w pikselach oryginału. Dopasowanie IoU 1:1 na wszystkich "
        "obiektach, "
        "filtr rozmiaru przy zliczaniu: recall liczy GT w przekroju, precision wykrycia "
        "w przekroju "
        "(wg ich własnej wysokości). Pokrycie nie ma precision.",
        "Fisheye wyłączony z wyniku (pominięte obrazy: "
        f"{skipped['fisheye']}); obrazy bez wiersza w JSONL: {skipped['bez_wiersza_w_jsonl']}; "
        f"z błędem odczytu: {skipped['blad_odczytu']}.",
    ]
    if meta:
        lines.append(
            f"Przebieg: profil {meta.get('profile')}, "
            f"konfiguracja {meta.get('config', 'domyślna')}, "
            f"detektory {','.join(meta.get('detectors', []))}, "
            f"próg wejściowy {meta.get('min_conf')}."
        )
    lines.append("")
    for scope, body in result.items():
        for kind, by_slice in body["typy"].items():
            lines.extend(
                [
                    f"## {scope}: {kind} (obrazy: {body['obrazy']})",
                    "",
                    "| rozmiar | GT | recall (IoU) | precision (IoU) | recall (pokrycie) |",
                    "|---|---:|---|---|---|",
                ]
            )
            for name, cells in by_slice.items():
                lines.append(
                    f"| {name} | {cells['recall_iou']['n']} | {_fmt_cell(cells['recall_iou'])} | "
                    f"{_fmt_cell(cells['precision_iou'])} | {_fmt_cell(cells['recall_pokrycie'])} |"
                )
            lines.append("")
    return "\n".join(lines)


def _parse_heights(text: str) -> tuple[float, ...]:
    try:
        values = tuple(float(v) for v in text.split(",") if v.strip())
    except ValueError as exc:
        raise ValidationError("annotations_invalid", "--min-height-px: lista liczb.") from exc
    if any(v <= 0 for v in values):
        raise ValidationError("annotations_invalid", "--min-height-px: liczby większe od 0.")
    return values


def _main_protocol(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.pred_jsonl is None or args.machine is None:
        parser.error("--protocol wymaga --index, --pred-jsonl i --machine")
    try:
        _check_threshold(args.iou)
        if not 0 < args.coverage_min <= 1:
            raise ValidationError("annotations_invalid", "--coverage-min: liczba z (0, 1].")
        heights = _parse_heights(args.min_height_px)
        index = _load_index(args.index)
        if index.get("limit") is not None and not args.force_measurement:
            print("Podzbiór debugowy (--limit): użyj --force-measurement.", file=sys.stderr)
            return 1
        results = load_jsonl_results(args.pred_jsonl)
        scopes, skipped = evaluate_protocol(
            args.index, results, min_conf=args.min_conf, iou_threshold=args.iou
        )
        if not scopes:
            print("Brak obrazów z indeksu w pliku wyników.", file=sys.stderr)
            return 1
        slices = build_slices(heights)
        result = protocol_result(scopes, slices, coverage_min=args.coverage_min)
        table = format_protocol_report(
            index,
            result,
            skipped,
            min_conf=args.min_conf,
            iou_threshold=args.iou,
            coverage_min=args.coverage_min,
            meta=results.meta,
        )
        print(table, end="")
        in_index = sum(1 for i in index["images"] if i["group"] not in _EXCLUDED_GROUPS)
        record = {
            "data": date.today().isoformat(),
            "maszyna": args.machine,
            "profil": resolve_profile(results.meta, args.profile),
            "commit": _commit(),
            "probka": (
                f"zbior publiczny {index.get('dataset')} bez fisheye; plik {args.pred_jsonl.name}; "
                f"przebieg: {results.meta}"
            ),
            "metryka": (
                f"protokol pomiaru: recall/precision IoU >= {args.iou}, pokrycie >= "
                f"{args.coverage_min}, rozmiar = wysokosc ramki w px, przedzial Wilsona 95%"
            ),
            "parametry": {
                "min_conf": args.min_conf,
                "iou": args.iou,
                "coverage_min": args.coverage_min,
                "min_height_px": list(heights),
                "koszyki_px": list(_BUCKET_EDGES),
            },
            "wynik": result,
            "pominiete": skipped,
            "liczebnosc_proby": {s.scope: s.images for s in scopes},
            "obrazy_w_indeksie_bez_fisheye": in_index,
            # ostatni zakres to „razem” (albo jedyny split)
            "pelny_przebieg": scopes[-1].images == in_index,
            "uwagi": "wynik glowny = przekroj progowy; wszystkie rozmiary: drugorzedny",
        }
        args.measure_dir.mkdir(parents=True, exist_ok=True)
        tag = f"_{args.tag}" if args.tag else ""
        base = args.measure_dir / (
            f"{record['data']}_{args.machine}_{index['dataset']}_protokol{tag}"
        )
        base.with_suffix(".json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        base.with_suffix(".md").write_text(table, encoding="utf-8", newline="\n")
        print(f"\nZapisano pomiar: {base.name}.json i .md w {args.measure_dir.name}/")
    except ValidationError as exc:
        print(exc.message_pl, file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"{_WRITE} ({type(exc).__name__})", file=sys.stderr)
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
