#!/usr/bin/env python3
"""Konwertuje adnotacje publicznych zbiorów do formatu z `docs/zbior_testowy.md` (A3.5).

    python scripts/import_public_dataset.py --dataset pp4av data/samples/public/pp4av
    python scripts/import_public_dataset.py --dataset wider_face_val data/samples/public/wider_face
    python scripts/import_public_dataset.py --dataset textocr data/samples/public/textocr --limit 50

Zbiory pobiera użytkownik. Skrypt NIE kopiuje obrazów: czyta adnotacje i nagłówki obrazów
(rozmiar), a wynik zapisuje do `data/samples/public/converted/<zbiór>/` (poza gitem):

    index.json                       liczności, podział, lista obrazów (id, split, grupa, ścieżka)
    annotations/<split>/<id>.json    jedno oznaczenie na obraz (obraz = 1-klatkowy klip, 0-40 ms)

Podział dev/test jest deterministyczny: pp4av według podfolderu (miasto/sekwencja), pozostałe
zbiory losowo w stałym ziarnie. Ewaluacja: `scripts/eval_detections.py --index ...`.
"""

from __future__ import annotations

import argparse
import itertools
import json
import random
import re
import struct
import sys
import time
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
_SRC = ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from core.errors import ValidationError  # noqa: E402
from core.types import Detection  # noqa: E402

FRAME_END_MS = 40  # obraz statyczny = jedna klatka przy 25 kl./s
DEFAULT_SEED = 42
DEFAULT_TEST_FRACTION = 0.3
DATASETS = ("pp4av", "wider_face_val", "textocr")
SAMPLES_DIR = ROOT / "data" / "samples"
DEFAULT_OUT = SAMPLES_DIR / "public" / "converted"
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
_PP4AV_CLASSES = {0: "face", 1: "plate"}
# Podział PP4AV (zatwierdzony 2026-12-14, wariant A): potencjalnie powiązane źródła zawsze po
# tej samej stronie. Jednostką podziału jest grupa, nie podfolder; do raportów zostaje podfolder.
PP4AV_SPLIT_GROUPS = {
    "zurich": "zurich_switzerland",
    "switzerland": "zurich_switzerland",
    "netherlands_day": "netherlands",
    "netherlands_night": "netherlands",
}
PP4AV_TEST_GROUPS = (
    "paris",
    "zurich_switzerland",
)  # reszta (netherlands, strasbourg, stuttgart) = dev


class ImportError_(Exception):
    """Błąd importu (komunikat po polsku)."""


@dataclass
class ImageRecord:
    id: str
    image: str  # ścieżka względem katalogu zbioru albo `plik.zip!element`
    group: str  # podgrupa do raportów (np. podfolder PP4AV)
    width: int
    height: int
    detections: list[Detection] = field(default_factory=list)
    split_group: str = ""  # jednostka podziału dev/test (puste = group)

    def __post_init__(self) -> None:
        if not self.split_group:
            self.split_group = self.group


@dataclass
class Imported:
    types: tuple[str, ...]  # typy faktycznie oznaczane w zbiorze (reszta nie jest oceniana)
    records: list[ImageRecord] = field(default_factory=list)
    skipped: Counter[str] = field(default_factory=Counter)
    note: str = ""


# --- rozmiar obrazu z nagłówka (bez zależności od PIL) -------------------------------


def image_size(path: Path) -> tuple[int, int]:
    """Szerokość i wysokość PNG albo JPEG z samego nagłówka."""
    with path.open("rb") as handle:
        head = handle.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            width, height = struct.unpack(">II", head[16:24])
            return int(width), int(height)
        if head[:2] == b"\xff\xd8":
            handle.seek(2)
            return _jpeg_size(handle)
    raise ImportError_(f"Nieobsługiwany format obrazu: {path.name}.")


def _jpeg_size(handle: Any) -> tuple[int, int]:
    while True:
        marker = handle.read(2)
        if len(marker) < 2 or marker[0] != 0xFF:
            raise ImportError_("Uszkodzony nagłówek JPEG.")
        code = marker[1]
        if code == 0xFF:  # wypełnienie
            handle.seek(-1, 1)
            continue
        if code in (0xD8, 0x01) or 0xD0 <= code <= 0xD7:
            continue
        length = struct.unpack(">H", handle.read(2))[0]
        if 0xC0 <= code <= 0xCF and code not in (0xC4, 0xC8, 0xCC):
            _precision, height, width = struct.unpack(">BHH", handle.read(5))
            return int(width), int(height)
        handle.seek(length - 2, 1)


# --- pomocnicze ---------------------------------------------------------------------


def _clip_box(x: float, y: float, w: float, h: float) -> tuple[float, float, float, float] | None:
    x1, y1 = max(0.0, x), max(0.0, y)
    x2, y2 = min(1.0, x + w), min(1.0, y + h)
    if x2 - x1 <= 0 or y2 - y1 <= 0:
        return None
    return (round(x1, 6), round(y1, 6), round(x2 - x1, 6), round(y2 - y1, 6))


def _detection(
    index: int, kind: str, bbox: tuple[float, float, float, float], label: str | None = None
) -> Detection:
    return Detection(
        id=f"det_{index:04d}",
        type=kind,
        start_ms=0,
        end_ms=FRAME_END_MS,
        bbox=bbox,
        track_id=None,
        confidence=1.0,
        label=label,
        status="manual",
    )


def _safe_id(*parts: str) -> str:
    return _SAFE.sub("_", "__".join(parts))


def _too_small(w_norm: float, h_norm: float, width: int, height: int, min_px: int) -> bool:
    return min_px > 0 and min(w_norm * width, h_norm * height) < min_px


# --- adapter: PP4AV -----------------------------------------------------------------


def import_pp4av(root: Path, *, min_px: int, include_fisheye: bool) -> Imported:
    """PP4AV: `annotations/<grupa>/<obraz>.txt` (YOLO: klasa xc yc w h, 0 = twarz, 1 = tablica)
    i `images/<grupa>/<obraz>.png`. Podfolder `fisheye` pomijany (albo osobny split)."""
    ann_root, img_root = root / "annotations", root / "images"
    if not ann_root.is_dir() or not img_root.is_dir():
        raise ImportError_(
            f"W {root.name} brak podfolderów annotations/ i images/ (oczekiwany układ PP4AV)."
        )
    result = Imported(types=("face", "plate"))
    for group_dir in sorted(p for p in ann_root.iterdir() if p.is_dir()):
        group = group_dir.name
        if group == "fisheye" and not include_fisheye:
            result.skipped["obrazy_fisheye_pominiete"] += sum(1 for _ in group_dir.glob("*.txt"))
            continue
        for ann in sorted(group_dir.glob("*.txt")):
            image = img_root / group / f"{ann.stem}.png"
            if not image.is_file():
                result.skipped["brak_obrazu"] += 1
                continue
            width, height = image_size(image)
            dets: list[Detection] = []
            for line in ann.read_text(encoding="utf-8").splitlines():
                tokens = line.split()
                if not tokens:
                    continue
                if len(tokens) != 5:
                    result.skipped["zla_linia"] += 1
                    continue
                kind = _PP4AV_CLASSES.get(int(float(tokens[0])))
                if kind is None:
                    result.skipped["nieznana_klasa"] += 1
                    continue
                xc, yc, w, h = (float(v) for v in tokens[1:])
                if _too_small(w, h, width, height, min_px):
                    result.skipped["za_male"] += 1
                    continue
                box = _clip_box(xc - w / 2, yc - h / 2, w, h)
                if box is None:
                    result.skipped["pusta_ramka"] += 1
                    continue
                dets.append(_detection(len(dets) + 1, kind, box))
            result.records.append(
                ImageRecord(
                    id=_safe_id(group, ann.stem),
                    image=(Path("images") / group / image.name).as_posix(),
                    group=group,
                    width=width,
                    height=height,
                    detections=dets,
                    split_group=PP4AV_SPLIT_GROUPS.get(group, group),
                )
            )
    return result


# --- adapter: WIDER FACE (val) ------------------------------------------------------


def import_wider_face_val(root: Path, *, min_px: int) -> Imported:
    """WIDER FACE val: `wider_face_split/wider_face_val_bbx_gt.txt` (piksele: x1 y1 w h blur
    expression illumination invalid occlusion pose) i `WIDER_val/images/<wydarzenie>/<plik>.jpg`.
    Ramki z `invalid=1` są pomijane (tak jak w oficjalnej ocenie)."""
    gt = root / "wider_face_split" / "wider_face_val_bbx_gt.txt"
    img_root = root / "WIDER_val" / "images"
    if not gt.is_file() or not img_root.is_dir():
        raise ImportError_(
            "Brak wider_face_split/wider_face_val_bbx_gt.txt albo WIDER_val/images/ w zbiorze."
        )
    lines = gt.read_text(encoding="utf-8").splitlines()
    result = Imported(types=("face",))
    position = 0
    while position < len(lines):
        name = lines[position].strip()
        if not name:
            position += 1
            continue
        count = int(lines[position + 1])
        body = lines[position + 2 : position + 2 + max(count, 1)]  # 0 twarzy = jedna linia zer
        position += 2 + max(count, 1)
        image = img_root / name
        if not image.is_file():
            result.skipped["brak_obrazu"] += 1
            continue
        width, height = image_size(image)
        dets: list[Detection] = []
        for line in body[:count]:
            fields = line.split()
            x, y, w, h = (float(v) for v in fields[:4])
            if int(fields[7]) == 1:  # invalid
                result.skipped["invalid"] += 1
                continue
            if w <= 0 or h <= 0:
                result.skipped["pusta_ramka"] += 1
                continue
            if min_px > 0 and min(w, h) < min_px:
                result.skipped["za_male"] += 1
                continue
            box = _clip_box(x / width, y / height, w / width, h / height)
            if box is None:
                result.skipped["pusta_ramka"] += 1
                continue
            dets.append(_detection(len(dets) + 1, "face", box))
        event = name.split("/")[0]
        result.records.append(
            ImageRecord(
                id=_safe_id(event, Path(name).stem),
                image=(Path("WIDER_val") / "images" / name).as_posix(),
                group=event,
                width=width,
                height=height,
                detections=dets,
            )
        )
    return result


# --- adapter: TextOCR ---------------------------------------------------------------


def import_textocr(root: Path, *, min_px: int, skip_illegible: bool) -> Imported:
    """TextOCR (JSON jak COCO-Text v2): `imgs`, `anns` (bbox = [x, y, w, h] w pikselach,
    points = wielokąt), `imgToAnns`. Rozmiary obrazów są w JSON. Łańcuch `.` oznacza tekst
    nieczytelny: ramka zostaje (tekst do zasłonięcia), z etykietą `illegible`."""
    candidates = sorted(root.glob("TextOCR_*_val.json")) or sorted(root.glob("TextOCR_*.json"))
    if len(candidates) != 1:
        raise ImportError_(
            f"Oczekiwano jednego pliku TextOCR_*_val.json w {root.name}, jest {len(candidates)}."
        )
    data = json.loads(candidates[0].read_text(encoding="utf-8"))
    for key in ("imgs", "anns", "imgToAnns"):
        if key not in data:
            raise ImportError_(f"W JSON TextOCR brak pola `{key}`.")
    zip_path = root / "train_val_images.zip"
    members: set[str] = set(zipfile.ZipFile(zip_path).namelist()) if zip_path.is_file() else set()
    result = Imported(types=("text",))
    if not members:
        result.note = "brak train_val_images.zip: nie sprawdzono istnienia obrazów"
    for image_id in sorted(data["imgs"]):
        meta = data["imgs"][image_id]
        width, height = int(meta["width"]), int(meta["height"])
        loose_ref: str | None = None
        for folder in ("val_images", "train_images"):
            if (root / folder / f"{image_id}.jpg").is_file():
                loose_ref = f"{folder}/{image_id}.jpg"
                break
        member = f"train_images/{image_id}.jpg"  # w JSON jest `train/`, w archiwum `train_images/`
        if loose_ref is not None:
            ref = loose_ref
        elif member in members:
            ref = f"{zip_path.name}!{member}"
        elif members:
            result.skipped["brak_obrazu"] += 1
            continue
        else:
            ref = f"{zip_path.name}!{member}"
        dets: list[Detection] = []
        for ann_id in data["imgToAnns"].get(image_id, []):
            ann = data["anns"][ann_id]
            illegible = ann.get("utf8_string") == "."
            if illegible and skip_illegible:
                result.skipped["nieczytelne_pominiete"] += 1
                continue
            x, y, w, h = _textocr_box(ann)
            if w <= 0 or h <= 0:
                result.skipped["pusta_ramka"] += 1
                continue
            if min_px > 0 and min(w, h) < min_px:
                result.skipped["za_male"] += 1
                continue
            box = _clip_box(x / width, y / height, w / width, h / height)
            if box is None:
                result.skipped["pusta_ramka"] += 1
                continue
            if illegible:
                result.skipped["nieczytelne_zachowane"] += 1
            dets.append(_detection(len(dets) + 1, "text", box, "illegible" if illegible else None))
        result.records.append(
            ImageRecord(
                id=image_id, image=ref, group="val", width=width, height=height, detections=dets
            )
        )
    return result


def _textocr_box(ann: dict[str, Any]) -> tuple[float, float, float, float]:
    bbox = ann.get("bbox")
    if isinstance(bbox, list) and len(bbox) == 4 and float(bbox[2]) > 0 and float(bbox[3]) > 0:
        return tuple(float(v) for v in bbox)  # type: ignore[return-value]
    points = ann.get("points")
    if isinstance(points, list) and len(points) >= 4:
        xs, ys = points[0::2], points[1::2]
        return float(min(xs)), float(min(ys)), float(max(xs) - min(xs)), float(max(ys) - min(ys))
    return 0.0, 0.0, 0.0, 0.0


# --- podział dev/test i limit --------------------------------------------------------


def split_by_group(
    records: list[ImageRecord], test_fraction: float, forced_test: set[str] | None = None
) -> dict[str, str]:
    """Przydziela całe grupy (miasta/sekwencje) do `test` albo `dev`, bez losowania.

    Wybiera podzbiór grup, którego udział obrazów jest najbliższy `test_fraction` (przegląd
    wszystkich podzbiorów; remis rozstrzyga kolejność alfabetyczna). Obie części są niepuste.
    """
    sizes = Counter(r.split_group for r in records)
    groups = sorted(sizes)
    if forced_test is not None:
        unknown = forced_test - set(groups)
        if unknown:
            raise ImportError_(f"Nieznane grupy w --test-groups: {', '.join(sorted(unknown))}.")
        chosen = set(forced_test)
    else:
        if len(groups) < 2:
            raise ImportError_("Podział po grupach wymaga co najmniej dwóch podfolderów.")
        # koszt = średnia odchyłka udziału w test od `test_fraction`, liczona dla liczby obrazów
        # i dla obiektów każdego typu (żeby test nie został np. bez twarzy)
        weights: dict[str, Counter[str]] = {g: Counter() for g in groups}
        for r in records:
            weights[r.split_group]["_obrazy"] += 1
            weights[r.split_group].update(d.type for d in r.detections)
        keys = sorted({k for w in weights.values() for k in w})
        totals = {k: sum(w[k] for w in weights.values()) for k in keys}
        best: tuple[float, tuple[str, ...]] | None = None
        for r in range(1, len(groups)):
            for combo in itertools.combinations(groups, r):
                gaps = [
                    abs(sum(weights[g][k] for g in combo) / totals[k] - test_fraction)
                    for k in keys
                    if totals[k] > 0
                ]
                cost = sum(gaps) / len(gaps)
                if best is None or cost < best[0] - 1e-12:
                    best = (cost, combo)
        assert best is not None
        chosen = set(best[1])
    return {g: ("test" if g in chosen else "dev") for g in groups}


def split_random(records: list[ImageRecord], test_fraction: float, seed: int) -> dict[str, str]:
    """Obraz po obrazie, stałe ziarno (kolejność wejściowa posortowana po id)."""
    ids = sorted(r.id for r in records)
    random.Random(seed).shuffle(ids)
    n_test = max(1, round(len(ids) * test_fraction)) if len(ids) > 1 else 0
    test = set(ids[:n_test])
    return {i: ("test" if i in test else "dev") for i in ids}


def apply_limit(split_of: dict[str, str], limit: int | None, seed: int) -> set[str] | None:
    """Zwraca id obrazów do zachowania (`None` = wszystkie). Limit dzieli się proporcjonalnie
    między splity, a wybór w obrębie splitu jest losowy ze stałym ziarnem."""
    if limit is None or limit >= len(split_of):
        return None
    by_split: dict[str, list[str]] = {}
    for image_id, split in sorted(split_of.items()):
        by_split.setdefault(split, []).append(image_id)
    keep: set[str] = set()
    rng = random.Random(seed)
    for split in sorted(by_split):
        ids = by_split[split]
        quota = max(1, round(limit * len(ids) / len(split_of)))
        keep.update(rng.sample(ids, min(quota, len(ids))))
    return keep


# --- zapis --------------------------------------------------------------------------


def check_output_dir(out: Path) -> None:
    resolved = out.resolve()
    inside_repo = resolved == ROOT or ROOT in resolved.parents
    in_samples = SAMPLES_DIR in resolved.parents
    if inside_repo and not in_samples:
        raise ImportError_(
            "Wynik zapisuję tylko w data/samples/ (poza gitem) albo poza repozytorium."
        )


def build_index(
    name: str,
    root: Path,
    imported: Imported,
    assignment: dict[str, str],
    *,
    seed: int,
    limit: int | None,
    test_fraction: float,
    min_px: int,
) -> dict[str, Any]:
    images = []
    splits: dict[str, dict[str, Any]] = {}
    for record in sorted(imported.records, key=lambda r: r.id):
        split = assignment[record.id]
        objects = Counter(d.type for d in record.detections)
        images.append(
            {
                "id": record.id,
                "split": split,
                "group": record.group,
                "split_group": record.split_group,
                "image": record.image,
                "width": record.width,
                "height": record.height,
                "objects": dict(objects),
            }
        )
        info = splits.setdefault(split, {"images": 0, "objects": Counter()})
        info["images"] += 1
        info["objects"].update(objects)
    for info in splits.values():
        info["objects"] = {k: info["objects"].get(k, 0) for k in imported.types}
    return {
        "dataset": name,
        "format": 1,
        "dataset_dir": str(root.resolve()),
        "types": list(imported.types),
        "seed": seed,
        "limit": limit,
        "test_fraction": test_fraction,
        "min_side_px": min_px,
        "frame_ms": [0, FRAME_END_MS],
        "splits": splits,
        "skipped": dict(imported.skipped),
        "note": imported.note,
        "images": images,
    }


def write_dataset(out: Path, imported: Imported, index: dict[str, Any]) -> None:
    split_of = {i["id"]: i["split"] for i in index["images"]}
    for record in imported.records:
        split = split_of[record.id]
        path = out / "annotations" / split / f"{record.id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"media": record.image, "detections": [d.to_dict() for d in record.detections]}
        path.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
    )


def format_summary(index: dict[str, Any]) -> str:
    lines = [f"Zbiór: {index['dataset']}  (typy oceniane: {', '.join(index['types'])})"]
    for split in sorted(index["splits"]):
        info = index["splits"][split]
        objs = ", ".join(f"{k}={v}" for k, v in info["objects"].items())
        lines.append(f"  {split:<8} obrazy: {info['images']:>6}   obiekty: {objs}")
    if index["skipped"]:
        lines.append("  pominięte: " + ", ".join(f"{k}={v}" for k, v in index["skipped"].items()))
    if index["note"]:
        lines.append(f"  uwaga: {index['note']}")
    return "\n".join(lines)


def run(args: argparse.Namespace) -> dict[str, Any]:
    started = time.perf_counter()
    root: Path = args.dataset_dir
    if not root.is_dir():
        raise ImportError_(f"Brak katalogu zbioru: {root.name}.")
    if args.limit is not None and args.limit < 1:
        raise ImportError_("--limit musi być dodatnie.")
    if not 0 < args.test_fraction < 1:
        raise ImportError_("--test-fraction musi być w przedziale (0, 1).")
    if args.dataset == "pp4av":
        imported = import_pp4av(root, min_px=args.min_size_px, include_fisheye=args.include_fisheye)
    elif args.dataset == "wider_face_val":
        imported = import_wider_face_val(root, min_px=args.min_size_px)
    else:
        imported = import_textocr(root, min_px=args.min_size_px, skip_illegible=args.skip_illegible)
    if not imported.records:
        raise ImportError_("Nie znaleziono żadnych obrazów z adnotacjami.")
    ids = [r.id for r in imported.records]
    if len(ids) != len(set(ids)):
        raise ImportError_("Identyfikatory obrazów nie są unikalne.")

    if args.dataset == "pp4av":
        regular = [r for r in imported.records if r.group != "fisheye"]
        present = {r.split_group for r in regular}
        forced: set[str] | None
        if args.test_groups == "auto":
            forced = None  # dobór automatyczny (udział obrazów i obiektów)
        elif args.test_groups:
            forced = set(args.test_groups.split(","))
        else:
            forced = set(PP4AV_TEST_GROUPS) & present  # zatwierdzony podział (wariant A)
        group_split = split_by_group(regular, args.test_fraction, forced)
        if len(set(group_split.values())) < 2:
            raise ImportError_("Podział PP4AV musi mieć niepuste dev i test.")
        assignment = {
            r.id: ("fisheye" if r.group == "fisheye" else group_split[r.split_group])
            for r in imported.records
        }
    else:
        assignment = split_random(imported.records, args.test_fraction, args.seed)

    keep = apply_limit(assignment, args.limit, args.seed)
    if keep is not None:
        imported.records = [r for r in imported.records if r.id in keep]
        assignment = {k: v for k, v in assignment.items() if k in keep}

    out = args.output_dir or DEFAULT_OUT / (
        args.dataset if args.limit is None else f"{args.dataset}_limit{args.limit}"
    )
    check_output_dir(out)
    index = build_index(
        args.dataset,
        root,
        imported,
        assignment,
        seed=args.seed,
        limit=args.limit,
        test_fraction=args.test_fraction,
        min_px=args.min_size_px,
    )
    write_dataset(out, imported, index)
    print(format_summary(index))
    print(f"Zapisano: {out}")
    print(
        f"perf import_public_dataset dataset={args.dataset} "
        f"took={time.perf_counter() - started:.1f}s"
    )
    return index


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--dataset", required=True, choices=DATASETS)
    ap.add_argument("dataset_dir", type=Path, help="katalog pobranego zbioru")
    ap.add_argument("--limit", type=int, help="mały podzbiór (debug na laptopie), proporcjonalnie")
    ap.add_argument("--seed", type=int, default=DEFAULT_SEED, help="ziarno (domyślnie 42)")
    ap.add_argument("--test-fraction", type=float, default=DEFAULT_TEST_FRACTION)
    ap.add_argument(
        "--output-dir", type=Path, help="domyślnie data/samples/public/converted/<zbiór>"
    )
    ap.add_argument(
        "--min-size-px", type=int, default=0, help="pomiń obiekty o krótszym boku < N px"
    )
    ap.add_argument("--include-fisheye", action="store_true", help="pp4av: osobny split `fisheye`")
    ap.add_argument(
        "--test-groups",
        help="pp4av: grupy do `test` po przecinku albo `auto` (domyślnie zatwierdzone)",
    )
    ap.add_argument("--skip-illegible", action="store_true", help="textocr: pomiń ramki z `.`")
    args = ap.parse_args(argv)
    try:
        run(args)
    except (ImportError_, ValidationError) as exc:
        print(f"Błąd: {getattr(exc, 'message_pl', None) or exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, json.JSONDecodeError, zipfile.BadZipFile) as exc:
        print(f"Błąd odczytu zbioru ({type(exc).__name__}): sprawdź układ plików.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
