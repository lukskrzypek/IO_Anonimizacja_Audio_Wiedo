#!/usr/bin/env python3
"""Diagnostyka pomiaru na PP4AV: czy niski recall wynika z pomiaru, czy z modelu.

Podkomendy (wyniki do `docs/pomiary/`, nic nie zmienia detektorów):

    python scripts/analiza_pp4av.py selftest   # krok 0: ewaluator na sobie (GT jako wykrycia)
    python scripts/analiza_pp4av.py format     # krok 1: format i statystyki per podfolder
    python scripts/analiza_pp4av.py bins --pred <plik.jsonl> --threshold 0.5   # krok 4

Wszystko liczone na `data/samples/public/converted/pp4av/` (poza gitem).
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import cv2

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))
sys.path.insert(0, str(_ROOT / "scripts"))

import eval_detections as ev  # noqa: E402
import import_public_dataset as imp  # noqa: E402

from core.types import Detection  # noqa: E402

CONVERTED = _ROOT / "data" / "samples" / "public" / "converted" / "pp4av"
RAW = _ROOT / "data" / "samples" / "public" / "pp4av"
POMIARY = _ROOT / "docs" / "pomiary"
GROUPS = (
    "zurich",
    "strasbourg",
    "stuttgart",
    "switzerland",
    "netherlands_day",
    "netherlands_night",
    "paris",
    "fisheye",
)
DECODE_CHECK = 10  # tyle obrazów na podfolder dekodujemy OpenCV-em do kontroli wymiarów
BIN_EDGES = (12, 24, 48, 96)
BIN_NAMES = ("<12", "12-24", "24-48", "48-96", ">96")


def bin_of(height_px: float) -> int:
    for number, edge in enumerate(BIN_EDGES):
        if height_px < edge:
            return number
    return len(BIN_EDGES)


_BASE = {"dir": CONVERTED}  # katalog skonwertowanego zbioru (podmieniany dla WIDER FACE)


def load_index() -> dict[str, Any]:
    return json.loads((_BASE["dir"] / "index.json").read_text(encoding="utf-8"))


def load_truth(split: str, image_id: str) -> list[Detection]:
    dets, _ = ev.load_detections(_BASE["dir"] / "annotations" / split / f"{image_id}.json")
    return dets


# --- krok 0: ewaluator na sobie -------------------------------------------------------


def _fit(box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Mieści ramkę w kadrze 0-1 (Detection tego wymaga); przy braku miejsca przycina rozmiar."""
    x, y, w, h = box
    w, h = min(w, 1.0), min(h, 1.0)
    return (min(max(x, 0.0), 1.0 - w), min(max(y, 0.0), 1.0 - h), w, h)


def _shift(det: Detection, dx: float) -> Detection:
    assert det.bbox is not None
    x, y, w, h = det.bbox
    return replace(det, bbox=_fit((x + dx, y, w, h)))  # dx = ułamek szerokości obrazu


def _swap(det: Detection) -> Detection:
    assert det.bbox is not None
    x, y, w, h = det.bbox
    return replace(det, bbox=_fit((y, x, h, w)))


def _totals(rows_per_image: list[list[ev.ScoreRow]], kind: str) -> ev.ScoreRow:
    found = [r for rows in rows_per_image for r in rows if r.type == kind]
    return ev.ScoreRow(
        kind,
        sum(r.truths for r in found),
        sum(r.predictions for r in found),
        sum(r.hits for r in found),
        sum(r.false_positives for r in found),
        sum(r.false_negatives for r in found),
    )


def selftest() -> dict[str, Any]:
    index = load_index()
    variants: dict[str, Any] = {
        "gt_jako_wykrycia": lambda d, w, h: d,
        "gt_przesuniete_o_10pct_szerokosci_obrazu": lambda d, w, h: _shift(d, 0.10),
        "gt_przesuniete_o_10pct_szerokosci_ramki": lambda d, w, h: replace(
            d,
            bbox=_fit((d.bbox[0] + 0.10 * d.bbox[2], *d.bbox[1:])),
        ),
        "gt_z_zamienionymi_osiami": lambda d, w, h: _swap(d),
    }
    result: dict[str, Any] = {}
    for name, fn in variants.items():
        per_split: dict[str, Any] = {}
        for split in ("dev", "test"):
            per_image: list[list[ev.ScoreRow]] = []
            for item in index["images"]:
                if item["split"] != split:
                    continue
                truth = load_truth(split, item["id"])
                preds = [fn(d, item["width"], item["height"]) for d in truth]
                rows = {r.type: r for r in ev.evaluate(truth, preds)}
                per_image.append(
                    [rows.get(k, ev.ScoreRow(k, 0, 0, 0, 0, 0)) for k in ("face", "plate")]
                )
            per_split[split] = {k: _row(_totals(per_image, k)) for k in ("face", "plate")}
        result[name] = per_split
    result["przez_jsonl"] = _selftest_jsonl(index)
    return result


def _row(r: ev.ScoreRow) -> dict[str, Any]:
    return {
        "oznaczenia": r.truths,
        "wykrycia": r.predictions,
        "trafienia": r.hits,
        "precision": round(r.precision, 4),
        "recall": round(r.recall, 4),
    }


def _selftest_jsonl(index: dict[str, Any]) -> dict[str, Any]:
    """GT jako JSONL w formacie `run_detectors.py` (zaokrąglenie 6 miejsc), ścieżka --pred-jsonl."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "gt.jsonl"
        with path.open("w", encoding="utf-8") as out:
            out.write(json.dumps({"_meta": {"dataset": "pp4av", "profile": "selftest"}}) + "\n")
            for item in index["images"]:
                truth = load_truth(item["split"], item["id"])
                row = {
                    "id": item["id"],
                    "split": item["split"],
                    "ms_by": {},
                    "detections": [
                        {"type": d.type, "bbox": [round(v, 6) for v in d.bbox], "confidence": 0.9}
                        for d in truth
                        if d.bbox
                    ],
                }
                out.write(json.dumps(row) + "\n")
        results = ev.load_jsonl_results(path)
        splits, _chosen = ev.evaluate_sweep(
            CONVERTED / "index.json", results, (0.5,), group_threshold=0.5
        )
        return {
            s.split: {r.type: _row(r) for r in s.table[0.5] if r.type != "razem"} for s in splits
        }


# --- krok 1: format i statystyki per podfolder -----------------------------------------


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def format_stats() -> dict[str, Any]:
    """Statystyki z SUROWYCH plików .txt i obrazów (nie z konwersji); obok liczby po konwersji."""
    index = load_index()
    converted: dict[str, Counter[str]] = defaultdict(Counter)
    for item in index["images"]:
        converted[item["group"]].update(item["objects"])
    out: dict[str, Any] = {}
    for group in GROUPS:
        ann_dir = RAW / "annotations" / group
        files = sorted(ann_dir.glob("*.txt"))
        sizes: Counter[tuple[int, int]] = Counter()
        header_mismatch = 0
        decoded = 0
        hdr = {i["id"]: (i["width"], i["height"]) for i in index["images"] if i["group"] == group}
        cls: dict[int, dict[str, list[float]]] = {
            0: {"w": [], "h": [], "wn": [], "hn": []},
            1: {"w": [], "h": [], "wn": [], "hn": []},
        }
        counts: Counter[int] = Counter()
        out_of_range = 0
        other_class = 0
        bad_lines = 0
        for ann in files:
            png = RAW / "images" / group / f"{ann.stem}.png"
            if not png.is_file():
                continue
            width, height = imp.image_size(png)  # z nagłówka PNG (szybko)
            if decoded < DECODE_CHECK:  # kontrola: wymiary z dekodera OpenCV = z nagłówka
                decoded += 1
                image = cv2.imread(str(png))
                if image is None or image.shape[:2] != (height, width):
                    header_mismatch += 1
            sizes[(width, height)] += 1
            key = f"{group}__{ann.stem}"
            if key in hdr and hdr[key] != (width, height):
                header_mismatch += 1
            for line in ann.read_text(encoding="utf-8").splitlines():
                tokens = line.split()
                if not tokens:
                    continue
                if len(tokens) != 5:
                    bad_lines += 1
                    continue
                klass = int(float(tokens[0]))
                values = [float(v) for v in tokens[1:]]
                if any(v < 0 or v > 1 for v in values):
                    out_of_range += 1
                if klass not in cls:
                    other_class += 1
                    continue
                counts[klass] += 1
                cls[klass]["w"].append(values[2] * width)
                cls[klass]["h"].append(values[3] * height)
        dims = sorted(sizes)
        entry: dict[str, Any] = {
            "obrazy": len(files),
            "wymiary_min": list(dims[0]) if dims else None,
            "wymiary_max": list(dims[-1]) if dims else None,
            "wymiary_najczestsze": list(sizes.most_common(1)[0][0]) if sizes else None,
            "wymiary_wszystkie": {f"{w}x{h}": n for (w, h), n in sorted(sizes.items())},
            "gt_klasa0": counts[0],
            "gt_klasa1": counts[1],
            "inne_klasy": other_class,
            "zle_linie": bad_lines,
            "wartosci_poza_0_1": out_of_range,
            "rozmiar_naglowek_vs_dekoder_niezgodnych": header_mismatch,
            "w_indeksie_po_konwersji": dict(converted.get(group, {})),
        }
        for klass, name in ((0, "klasa0"), (1, "klasa1")):
            ws, hs = cls[klass]["w"], cls[klass]["h"]
            entry[f"{name}_mediana_w_px"] = _median(ws)
            entry[f"{name}_mediana_h_px"] = _median(hs)
            ratios = [w / h for w, h in zip(ws, hs, strict=True) if h > 0]
            entry[f"{name}_mediana_w_przez_h"] = (
                round(statistics.median(ratios), 2) if ratios else None
            )
            entry[f"{name}_udzial_szerszych_niz_wyzszych"] = (
                round(sum(1 for r in ratios if r > 1) / len(ratios), 3) if ratios else None
            )
        out[group] = entry
    return out


# --- krok 4: recall w koszykach rozmiaru ----------------------------------------------


def bins_report(
    pred_path: Path | None,
    threshold: float,
    *,
    min_height_px: float = 0.0,
    iou: float = 0.5,
) -> dict[str, Any]:
    """Recall i liczba GT w koszykach wysokości ramki [px oryginału], per typ i podfolder."""
    index = load_index()
    results = ev.load_jsonl_results(pred_path) if pred_path is not None else None
    # (group, typ, koszyk) -> [GT, trafienia]
    table: dict[tuple[str, str, int], list[int]] = defaultdict(lambda: [0, 0])
    for item in index["images"]:
        if results is not None and item["id"] not in results.predictions:
            continue
        truth = load_truth(item["split"], item["id"])
        matched: set[int] = set()
        if results is not None:
            preds = [p for p in results.predictions[item["id"]] if p.confidence >= threshold]
            matched = {t for t, _p in ev.match_detections(truth, preds, iou_threshold=iou)}
        for number, det in enumerate(truth):
            assert det.bbox is not None
            height_px = det.bbox[3] * item["height"]
            if height_px < min_height_px:
                continue
            cell = table[(item["group"], det.type, bin_of(height_px))]
            cell[0] += 1
            cell[1] += 1 if number in matched else 0
    return _bins_to_dict(table)


def _bins_to_dict(table: dict[tuple[str, str, int], list[int]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    groups = sorted({k[0] for k in table})
    for group in [*groups, "RAZEM"]:
        out[group] = {}
        for kind in ("face", "plate"):
            cells: dict[str, dict[str, Any]] = {}
            for number, name in enumerate(BIN_NAMES):
                if group == "RAZEM":
                    gt = sum(v[0] for k, v in table.items() if k[1] == kind and k[2] == number)
                    hit = sum(v[1] for k, v in table.items() if k[1] == kind and k[2] == number)
                else:
                    gt, hit = table.get((group, kind, number), [0, 0])
                cells[name] = {
                    "gt": gt,
                    "trafienia": hit,
                    "recall": round(hit / gt, 3) if gt else None,
                }
            total = sum(c["gt"] for c in cells.values())
            small = cells["<12"]["gt"] + cells["12-24"]["gt"]

            def _rec(
                names: tuple[str, ...], cells: dict[str, dict[str, Any]] = cells
            ) -> float | None:
                gt = sum(cells[n]["gt"] for n in names)
                hit = sum(cells[n]["trafienia"] for n in names)
                return round(hit / gt, 3) if gt else None

            out[group][kind] = {
                "koszyki": cells,
                "recall_obiekty_od_24px": _rec(("24-48", "48-96", ">96")),
                "gt_od_24px": sum(cells[n]["gt"] for n in ("24-48", "48-96", ">96")),
                "recall_obiekty_od_48px": _rec(("48-96", ">96")),
                "gt_od_48px": sum(cells[n]["gt"] for n in ("48-96", ">96")),
                "gt_razem": total,
                "odsetek_gt_ponizej_24px": round(small / total, 3) if total else None,
            }
    return out


def diag_report(pred_path: Path, min_height_px: float = 24.0) -> dict[str, Any]:
    """Dla GT >= `min_height_px`: najlepsze IoU z jakimkolwiek wykryciem (próg 0,05) i jego pewność.

    Odróżnia „model nic tam nie widzi” (brak wykrycia nakładającego się z GT) od „ramka inna niż
    w GT” (nakładanie jest, ale IoU < 0,5, więc to pytanie o styl ramek, nie o recall detektora).
    """
    index = load_index()
    results = ev.load_jsonl_results(pred_path)
    stat: dict[str, dict[str, Any]] = {}
    for item in index["images"]:
        if item["id"] not in results.predictions:
            continue
        truth = load_truth(item["split"], item["id"])
        for det in truth:
            assert det.bbox is not None
            if det.bbox[3] * item["height"] < min_height_px:
                continue
            best_iou, best_conf = 0.0, 0.0
            for pred in results.predictions[item["id"]]:
                if pred.type != det.type or pred.bbox is None:
                    continue
                iou = ev.bbox_iou(det.bbox, pred.bbox)
                if iou > best_iou:
                    best_iou, best_conf = iou, pred.confidence
            cell = stat.setdefault(
                det.type,
                {"n": 0, "iou_ge_0.5": 0, "iou_0.3_0.5": 0, "iou_0.1_0.3": 0, "iou_lt_0.1": 0,
                 "iou_ge_0.5_i_pewnosc_ge_0.5": 0, "iou_ge_0.5_i_pewnosc_lt_0.5": 0},
            )  # fmt: skip
            cell["n"] += 1
            if best_iou >= 0.5:
                cell["iou_ge_0.5"] += 1
                cell[
                    "iou_ge_0.5_i_pewnosc_ge_0.5"
                    if best_conf >= 0.5
                    else "iou_ge_0.5_i_pewnosc_lt_0.5"
                ] += 1
            elif best_iou >= 0.3:
                cell["iou_0.3_0.5"] += 1
            elif best_iou >= 0.1:
                cell["iou_0.1_0.3"] += 1
            else:
                cell["iou_lt_0.1"] += 1
    return {"min_wysokosc_px": min_height_px, "wynik": stat}


def wider_report(pred_path: Path, index_dir: Path, thresholds: tuple[float, ...]) -> dict[str, Any]:
    """Krok 3: recall twarzy na WIDER FACE val (kontrola pomiaru na zbiorze o znanym wyniku)."""
    _BASE["dir"] = index_dir
    index = load_index()
    results = ev.load_jsonl_results(pred_path)
    out: dict[str, Any] = {}
    for thr in thresholds:
        gt_all = hit_all = 0
        pred_total = 0
        per_bin = [[0, 0] for _ in range(len(BIN_NAMES))]
        ge32 = [0, 0]
        images = 0
        for item in index["images"]:
            if item["id"] not in results.predictions:
                continue
            images += 1
            truth = [d for d in load_truth(item["split"], item["id"]) if d.type == "face"]
            preds = [
                p
                for p in results.predictions[item["id"]]
                if p.type == "face" and p.confidence >= thr
            ]
            pred_total += len(preds)
            matched = {t for t, _p in ev.match_detections(truth, preds)}
            for number, det in enumerate(truth):
                assert det.bbox is not None
                height_px = det.bbox[3] * item["height"]
                hit = 1 if number in matched else 0
                gt_all += 1
                hit_all += hit
                cell = per_bin[bin_of(height_px)]
                cell[0] += 1
                cell[1] += hit
                if height_px >= 32:
                    ge32[0] += 1
                    ge32[1] += hit
        out[f"{thr:g}"] = {
            "obrazy": images,
            "gt_razem": gt_all,
            "wykrycia": pred_total,
            "recall_razem": round(hit_all / gt_all, 4) if gt_all else None,
            "gt_wysokosc_od_32px": ge32[0],
            "recall_wysokosc_od_32px": round(ge32[1] / ge32[0], 4) if ge32[0] else None,
            "koszyki": {
                name: {
                    "gt": cell[0],
                    "recall": round(cell[1] / cell[0], 3) if cell[0] else None,
                }
                for name, cell in zip(BIN_NAMES, per_bin, strict=True)
            },
        }
    return out


def _write(name: str, payload: dict[str, Any]) -> Path:
    POMIARY.mkdir(parents=True, exist_ok=True)
    path = POMIARY / name
    record = {"data": date.today().isoformat(), **payload}
    path.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("selftest")
    sub.add_parser("format")
    bins = sub.add_parser("bins")
    bins.add_argument("--pred", type=Path, help="bez tego: tylko liczności GT w koszykach")
    bins.add_argument("--threshold", type=float, default=0.5)
    bins.add_argument("--name", default="pp4av_koszyki_rozmiaru")
    bins.add_argument("--machine", default="laptop-cpu")
    bins.add_argument("--iou", type=float, default=0.5)
    wider = sub.add_parser("wider")
    wider.add_argument("--pred", type=Path, required=True)
    wider.add_argument(
        "--index-dir",
        type=Path,
        default=_ROOT / "data" / "samples" / "public" / "converted" / "wider_face_val",
    )
    diag = sub.add_parser("diag")
    diag.add_argument("--pred", type=Path, required=True)
    diag.add_argument("--min-height", type=float, default=24.0)
    diag.add_argument("--name", default="pp4av_diagnoza_iou")
    args = parser.parse_args(argv)
    if args.cmd == "diag":
        data = diag_report(args.pred, args.min_height)
        meta = ev.load_jsonl_results(args.pred).meta or {}
        path = _write(
            f"{date.today().isoformat()}_laptop-cpu_{args.name}.json",
            {"maszyna": "laptop-cpu", "profil": meta.get("profile"), "config": meta.get("config"),
             "wynik": data},
        )  # fmt: skip
    elif args.cmd == "wider":
        data = wider_report(args.pred, args.index_dir, (0.5, 0.3, 0.05))
        meta = ev.load_jsonl_results(args.pred).meta or {}
        path = _write(
            f"{date.today().isoformat()}_laptop-cpu_wider_face_val_kontrola_pomiaru.json",
            {
                "maszyna": "laptop-cpu",
                "profil": meta.get("profile"),
                "probka": "WIDER FACE val, 200 obrazów (--limit 200, ziarno 42), CPU",
                "wynik": data,
            },
        )
    elif args.cmd == "selftest":
        data = selftest()
        path = _write(
            f"{date.today().isoformat()}_laptop-cpu_pp4av_selftest_ewaluatora.json",
            {"maszyna": "laptop-cpu", "profil": "n/d (bez detektorów)", "wynik": data},
        )
    elif args.cmd == "format":
        data = format_stats()
        path = _write(
            f"{date.today().isoformat()}_laptop-cpu_pp4av_format_per_podfolder.json",
            {"maszyna": "laptop-cpu", "profil": "n/d (bez detektorów)", "wynik": data},
        )
    else:
        data = bins_report(args.pred, args.threshold, iou=args.iou)
        meta = (ev.load_jsonl_results(args.pred).meta if args.pred else None) or {}
        path = _write(
            f"{date.today().isoformat()}_{args.machine}_{args.name}.json",
            {
                "maszyna": args.machine,
                "profil": meta.get("profile"),
                "prog_ufnosci": args.threshold,
                "prog_iou": args.iou,
                "wynik": data,
            },
        )
    print(json.dumps(data, ensure_ascii=False, indent=1))
    print(f"Zapisano: {path.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
