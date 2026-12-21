#!/usr/bin/env python3
"""Uruchamia detektory na nagraniu, obrazie albo na zbiorze (tryb wsadowy) dla ewaluacji.

Pojedyncze nagranie lub obraz (JSON dla `eval_detections.py`):

    python scripts/run_detectors.py data/samples/wywiad_01.mp4 -o wykrycia.json --step-ms 500
    python scripts/eval_detections.py data/samples/annotations/wywiad_01.json wykrycia.json

Tryb wsadowy: lista obrazów z `index.json` (z `import_public_dataset.py`), modele ładowane raz,
wyniki strumieniowo do JSONL (jeden wiersz na obraz), z NISKIM progiem ufności (domyślnie 0,05),
żeby progi można było stroić później w `eval_detections.py` bez ponownego liczenia:

    python scripts/run_detectors.py --dataset pp4av --split dev --limit 100
    python scripts/run_detectors.py --index data/samples/public/converted/pp4av/index.json

Wznawianie: obrazy z `id` już obecnym w pliku wynikowym są pomijane (to samo polecenie).
Uszkodzony obraz trafia do pliku jako wiersz z polem `error` i nie przerywa przebiegu.
Progi z konfiguracji są nadpisywane tylko na czas tego przebiegu; logika detektorów się nie zmienia.
Profil: ``APP_PROFILE`` (domyślnie dev). Czas i liczba wykryć trafiają do logu ``perf``.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
import zipfile
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
_SCRIPTS = _ROOT / "scripts"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from measure_common import emit_actual_profile, install_probes  # noqa: E402

install_probes()

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from core.config import DEFAULT_PROFILE, ENV_PROFILE, load_profile  # noqa: E402
from core.types import Detection  # noqa: E402
from vision.detectors import (  # noqa: E402
    DbTextDetector,
    PlateDetector,
    YuNetFaceDetector,
    build_detectors,
)
from vision.settings import load_vision_settings  # noqa: E402

_IMAGES = {".jpg", ".jpeg", ".png", ".bmp"}
logger = logging.getLogger("run_detectors")
perf_logger = logging.getLogger("perf")

DEFAULT_MIN_CONF = 0.05
DEFAULT_SEED = 42
CONVERTED = _ROOT / "data" / "samples" / "public" / "converted"
_KINDS = ("face", "plate", "text")


def _iter_frames(path: Path, step_ms: int):  # type: ignore[no-untyped-def]
    if path.suffix.lower() in _IMAGES:
        image = cv2.imread(str(path))
        if image is None:
            raise SystemExit("Nie udało się odczytać obrazu.")
        yield 0, image
        return
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        raise SystemExit("Nie udało się otworzyć nagrania.")
    t_ms = 0
    try:
        while True:
            capture.set(cv2.CAP_PROP_POS_MSEC, t_ms)
            ok, frame = capture.read()
            if not ok:
                break
            yield t_ms, frame
            t_ms += step_ms
    finally:
        capture.release()


# --- tryb wsadowy -------------------------------------------------------------------


class BatchError(Exception):
    """Błąd trybu wsadowego (komunikat po polsku)."""


class ImageLoader:
    """Czyta obraz z pliku albo z archiwum (`archiwum.zip!element`), trzymając otwarte archiwa."""

    def __init__(self, dataset_dir: Path) -> None:
        self._dir = dataset_dir
        self._zips: dict[str, zipfile.ZipFile] = {}

    def load(self, ref: str) -> np.ndarray | None:
        if "!" in ref:
            archive, member = ref.split("!", 1)
            handle = self._zips.get(archive)
            if handle is None:
                handle = self._zips[archive] = zipfile.ZipFile(self._dir / archive)
            data = np.frombuffer(handle.read(member), dtype=np.uint8)
            return cv2.imdecode(data, cv2.IMREAD_COLOR)
        return cv2.imread(str(self._dir / ref))

    def close(self) -> None:
        for handle in self._zips.values():
            handle.close()


def resolve_index(index: Path | None, dataset: str | None) -> Path:
    if index is None:
        if dataset is None:
            raise BatchError("Podaj --index albo --dataset.")
        index = CONVERTED / dataset / "index.json"
    if not index.is_file():
        raise BatchError(f"Brak pliku {index.name}: uruchom scripts/import_public_dataset.py.")
    return index


def select_images(
    index: dict[str, Any], split: str, limit: int | None, seed: int = DEFAULT_SEED
) -> list[dict[str, Any]]:
    """Obrazy do przetworzenia: filtr splitu, potem (opcjonalny) limit, posortowane po `id`.

    Limit dzieli się proporcjonalnie między splity, a wybór jest losowy ze stałym ziarnem
    (ta sama logika co `--limit` w imporcie).
    """
    import import_public_dataset as imp

    items = [i for i in index["images"] if split == "all" or i["split"] == split]
    if not items:
        raise BatchError(f"Brak obrazów w splicie `{split}`.")
    if limit is not None:
        if limit < 1:
            raise BatchError("--limit musi być dodatnie.")
        keep = imp.apply_limit({i["id"]: i["split"] for i in items}, limit, seed)
        if keep is not None:
            items = [i for i in items if i["id"] in keep]
    return sorted(items, key=lambda i: i["id"])


def read_results(path: Path) -> tuple[dict[str, Any] | None, set[str]]:
    """Wczytuje istniejący JSONL: (meta, id gotowych obrazów). Uszkodzony wiersz (np. po
    przerwaniu zapisu) jest odrzucany, a plik przepisywany bez niego."""
    if not path.is_file():
        return None, set()
    meta: dict[str, Any] | None = None
    done: set[str] = set()
    good: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "_meta" in row:
            meta = row["_meta"]
        elif "id" in row:
            done.add(row["id"])
        else:
            continue
        good.append(line)
    if len(good) != len(path.read_text(encoding="utf-8").splitlines()):
        logger.warning("Odrzucono uszkodzony wiersz w pliku wyników (przerwany zapis).")
        path.write_text("\n".join(good) + ("\n" if good else ""), encoding="utf-8")
    return meta, done


def build_batch_detectors(
    kinds: list[str],
    profile_name: str,
    device: str | None,
    min_conf: float,
    tiles: str | None = None,
) -> dict[str, Any]:
    """Detektory z NISKIM progiem (nadpisanie wartości z konfiguracji tylko na ten przebieg)."""
    if not 0 < min_conf < 1:
        raise BatchError("--min-conf musi być z przedziału (0, 1).")
    profile = load_profile(profile_name)
    if device is not None:
        profile = replace(profile, device=device)
    settings = replace(
        load_vision_settings(profile_name),
        face_score_threshold=min_conf,
        plate_score_threshold=min_conf,
        text_box_thresh=min_conf,
    )
    if tiles == "off":
        settings = replace(
            settings,
            face_tiles=replace(settings.face_tiles, enabled=False),
            plate_tiles=replace(settings.plate_tiles, enabled=False),
        )
    elif tiles not in (None, "profile"):
        raise BatchError("--tiles: dozwolone off albo profile.")
    classes = {"face": YuNetFaceDetector, "plate": PlateDetector, "text": DbTextDetector}
    found = {kind: classes[kind](settings, profile, profile_name) for kind in kinds}
    stubs = [k for k, d in found.items() if getattr(d, "is_stub", False)]
    if stubs:
        raise BatchError(
            f"Detektor {', '.join(stubs)} jest atrapą (brak modelu lub pakietu): "
            "scripts/download_models.py. Wyniki byłyby puste."
        )
    return found


def _row(
    item: dict[str, Any], dets: list[Detection], ms_by: dict[str, float], error: str | None
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": item["id"],
        "split": item["split"],
        "ms": round(sum(ms_by.values()), 1),
        "ms_by": {k: round(v, 1) for k, v in ms_by.items()},
        "detections": [
            {
                "type": d.type,
                "bbox": [round(v, 6) for v in d.bbox] if d.bbox else None,
                "confidence": round(d.confidence, 4),
            }
            for d in dets
        ],
    }
    if error is not None:
        row["error"] = error
    return row


def process_images(
    items: list[dict[str, Any]],
    loader: ImageLoader,
    detectors: dict[str, Any],
    out: Any,
    *,
    done: set[str],
    progress_every: int,
) -> dict[str, Any]:
    """Przetwarza obrazy po kolei i zapisuje wiersz po każdym (flush). Zwraca statystyki."""
    todo = [i for i in items if i["id"] not in done]
    stats: dict[str, Any] = {
        "do_zrobienia": len(todo),
        "pominiete_wznowienie": len(items) - len(todo),
        "gotowe": 0,
        "bledy": 0,
        "ms_suma": 0.0,
    }
    started = time.perf_counter()
    for number, item in enumerate(todo, start=1):
        ms_by: dict[str, float] = {}
        dets: list[Detection] = []
        error: str | None = None
        try:
            image = loader.load(item["image"])
            if image is None:
                raise ValueError("nie udało się zdekodować obrazu")
            for kind, detector in detectors.items():
                t0 = time.perf_counter()
                dets.extend(detector.detect(image, 0))
                ms_by[kind] = (time.perf_counter() - t0) * 1000
        except Exception as exc:  # uszkodzony obraz nie przerywa całego przebiegu
            error = f"{type(exc).__name__}: {exc}"
            logger.warning("Pominięto obraz %s: %s", item["id"], error)
            dets, ms_by = [], {}
            stats["bledy"] += 1
        out.write(json.dumps(_row(item, dets, ms_by, error), ensure_ascii=False) + "\n")
        out.flush()
        stats["gotowe"] += 1
        stats["ms_suma"] += sum(ms_by.values())
        perf_logger.info(
            "perf stage=batch_image seconds=%.6f detections=%d error=%s",
            sum(ms_by.values()) / 1000,
            len(dets),
            error is not None,
        )
        if progress_every > 0 and (number % progress_every == 0 or number == len(todo)):
            elapsed = time.perf_counter() - started
            eta = elapsed / number * (len(todo) - number)
            print(
                f"[{number}/{len(todo)}] {elapsed / number * 1000:.0f} ms/obraz (z wczytaniem), "
                f"pozostało ok. {eta / 60:.1f} min",
                flush=True,
            )
    stats["czas_s"] = round(time.perf_counter() - started, 1)
    return stats


def run_batch(args: argparse.Namespace) -> int:
    index_path = resolve_index(args.index, args.dataset)
    index = json.loads(index_path.read_text(encoding="utf-8"))
    if args.dataset is not None and index.get("dataset") != args.dataset:
        raise BatchError("--dataset nie zgadza się z zawartością indeksu.")
    profile_name = args.profile or load_env_profile()
    kinds = (
        [k.strip() for k in args.detectors.split(",") if k.strip()]
        if args.detectors
        else [k for k in _KINDS if k in index.get("types", [])]
    )
    unknown = [k for k in kinds if k not in _KINDS]
    if unknown or not kinds:
        raise BatchError(f"--detectors: dozwolone {', '.join(_KINDS)}.")
    items = select_images(index, args.split, args.limit, args.seed)
    output = args.output or index_path.parent / f"predictions_{profile_name}.jsonl"
    meta = {
        "dataset": index.get("dataset"),
        "profile": profile_name,
        "detectors": kinds,
        "min_conf": args.min_conf,
    }
    if getattr(args, "tiles", None) is not None:
        meta["tiles"] = args.tiles
    old_meta, done = read_results(output)
    if old_meta is not None and old_meta != meta:
        raise BatchError(
            f"Plik {output.name} powstał z innymi ustawieniami ({old_meta}); "
            "użyj innego --output albo usuń go."
        )
    detectors = build_batch_detectors(
        kinds, profile_name, args.device, args.min_conf, tiles=getattr(args, "tiles", None)
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    loader = ImageLoader(Path(index["dataset_dir"]))
    try:
        with output.open("a", encoding="utf-8") as out:
            if old_meta is None:
                out.write(json.dumps({"_meta": meta}, ensure_ascii=False) + "\n")
            print(
                f"Zbiór {meta['dataset']}, split {args.split}: {len(items)} obrazów, "
                f"{len(done & {i['id'] for i in items})} już gotowych, detektory: "
                f"{','.join(kinds)}, "
                f"próg {args.min_conf}"
            )
            stats = process_images(
                items, loader, detectors, out, done=done, progress_every=args.progress_every
            )
    finally:
        loader.close()
    per_image = stats["ms_suma"] / stats["gotowe"] if stats["gotowe"] else 0.0
    print(
        f"Zrobiono {stats['gotowe']} obrazów w {stats['czas_s']} s "
        f"(średnio {per_image:.0f} ms/obraz bez wczytywania), błędy: {stats['bledy']}, "
        f"pominięte przy wznowieniu: {stats['pominiete_wznowienie']}. Wyniki: {output}"
    )
    return 0


def load_env_profile() -> str:
    import os

    return os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)


# --- pojedyncze nagranie ------------------------------------------------------------


def run_single(args: argparse.Namespace) -> int:
    if args.step_ms <= 0 or args.span_ms < 0:
        print("--step-ms musi być dodatnie, --span-ms nieujemne.", file=sys.stderr)
        return 1
    detectors = build_detectors()
    found: list[Detection] = []
    for t_ms, frame in _iter_frames(args.media, args.step_ms):
        for kind in args.types:
            for item in detectors[kind].detect(frame, t_ms):
                found.append(
                    replace(
                        item,
                        id=f"det_{len(found):05d}",
                        start_ms=max(0, t_ms - args.span_ms // 2),
                        end_ms=t_ms + args.span_ms // 2,
                    )
                )
    payload = {"media": args.media.name, "detections": [item.to_dict() for item in found]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Detekcja twarzy, tablic i tekstu -> JSON/JSONL.")
    parser.add_argument(
        "media", type=Path, nargs="?", help="Nagranie (MP4/MOV) lub obraz (JPG/PNG); bez --index."
    )
    parser.add_argument("--output", "-o", type=Path, help="Plik wyników (JSON albo JSONL).")
    parser.add_argument("--step-ms", type=int, default=500, help="Odstęp między klatkami (ms).")
    parser.add_argument(
        "--span-ms", type=int, default=0, help="Szerokość odcinka wokół klatki (ms), 0 = chwila."
    )
    parser.add_argument("--types", nargs="+", default=["face", "plate"], choices=["face", "plate"])
    batch = parser.add_argument_group("tryb wsadowy")
    batch.add_argument("--index", type=Path, help="index.json z import_public_dataset.py.")
    batch.add_argument("--dataset", choices=["pp4av", "wider_face_val", "textocr"])
    batch.add_argument("--split", choices=["dev", "test", "all"], default="all")
    batch.add_argument("--limit", type=int, help="mały podzbiór (proporcjonalnie, stałe ziarno)")
    batch.add_argument("--seed", type=int, default=DEFAULT_SEED)
    batch.add_argument("--device", choices=["cpu", "cuda"], help="domyślnie z profilu")
    batch.add_argument("--profile", choices=["dev", "gpu"], help="domyślnie APP_PROFILE")
    batch.add_argument("--detectors", help="np. face,plate,text (domyślnie typy zbioru)")
    batch.add_argument("--min-conf", type=float, default=DEFAULT_MIN_CONF, help="niski próg")
    batch.add_argument("--progress-every", type=int, default=25, help="co ile obrazów pasek")
    batch.add_argument(
        "--tiles",
        choices=["off", "profile"],
        default=None,
        help="off: bez kafelków; profile: kafelki wg profilu (domyślnie bez nadpisania)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    emit_actual_profile(args.profile or load_env_profile())
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if args.index is not None or args.dataset is not None:
        logging.getLogger("perf").setLevel(logging.WARNING)  # wiersz na obraz zalałby konsolę
        try:
            return run_batch(args)
        except BatchError as exc:
            print(f"Błąd: {exc}", file=sys.stderr)
            return 1
    if args.media is None or args.output is None:
        parser.error("podaj nagranie i --output albo --index/--dataset")
    return run_single(args)


def iter_results(path: Path) -> Iterator[dict[str, Any]]:
    """Wiersze wyników JSONL (bez nagłówka `_meta`)."""
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if "id" in row:
            yield row


if __name__ == "__main__":
    raise SystemExit(main())
