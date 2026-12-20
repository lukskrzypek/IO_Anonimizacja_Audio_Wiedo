#!/usr/bin/env python3
"""Test niezależności podziału: skrót perceptualny dHash 8x8 i pary o odległości Hamminga <= N.

    python scripts/check_dataset_overlap.py --machine laptop-cpu

Sprawdza (a) pary dev-test w PP4AV (wg `index.json` z `import_public_dataset.py`), (b) pary
PP4AV - WIDER FACE val, oraz pomocniczo macierz par między grupami (podfolderami) PP4AV.
Obrazów nie kopiuje; w raporcie są tylko nazwy plików. Wynik: `docs/pomiary/`.
dHash: obraz szary, zmniejszony do 9x8 (INTER_AREA), bit = piksel jaśniejszy od prawego sąsiada.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import date
from itertools import combinations
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import numpy.typing as npt

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "data" / "samples" / "public"
POMIARY = ROOT / "docs" / "pomiary"
_POPCOUNT = np.array([bin(i).count("1") for i in range(256)], dtype=np.uint8)

U64 = npt.NDArray[np.uint64]


def dhash(path: Path) -> int | None:
    """dHash 8x8 jako liczba 64-bitowa; ``None``, gdy obrazu nie da się odczytać."""
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        return None
    small = cv2.resize(image, (9, 8), interpolation=cv2.INTER_AREA).astype(np.int16)
    bits = (small[:, :-1] > small[:, 1:]).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value


def hamming_matrix(left: U64, right: U64) -> npt.NDArray[np.uint8]:
    """Odległości Hamminga każdy z każdym (``len(left) x len(right)``)."""
    xor = left[:, None] ^ right[None, :]
    as_bytes = xor.view(np.uint8).reshape(*xor.shape, 8)
    return _POPCOUNT[as_bytes].sum(axis=-1).astype(np.uint8)


def close_pairs(
    left: U64, right: U64, threshold: int, *, same_set: bool = False
) -> list[tuple[int, int, int]]:
    """Pary (i, j, odległość) z odległością <= threshold; przy ``same_set`` tylko i < j."""
    pairs: list[tuple[int, int, int]] = []
    for start in range(0, len(left), 256):
        block = hamming_matrix(left[start : start + 256], right)
        rows, cols = np.nonzero(block <= threshold)
        for r, c in zip(rows.tolist(), cols.tolist(), strict=True):
            i = start + r
            if same_set and c <= i:
                continue
            pairs.append((i, c, int(block[r, c])))
    return pairs


def _hash_all(root: Path, items: list[dict[str, Any]]) -> tuple[list[int], list[dict[str, Any]]]:
    hashes: list[int] = []
    kept: list[dict[str, Any]] = []
    for item in items:
        value = dhash(root / item["image"])
        if value is not None:
            hashes.append(value)
            kept.append(item)
    return hashes, kept


def _commit() -> str:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            cwd=ROOT,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return out.stdout.strip() or "nieznany"
    except OSError:
        return "nieznany"


def group_table(index: dict[str, Any]) -> list[dict[str, Any]]:
    """Liczba obrazów i obiektów każdego typu w grupie (podfolderze) wg `index.json`."""
    rows: dict[str, dict[str, Any]] = {}
    for item in index["images"]:
        row = rows.setdefault(
            item["group"], {"grupa": item["group"], "split": item["split"], "obrazy": 0}
        )
        row["obrazy"] += 1
        for kind, count in item["objects"].items():
            row[kind] = row.get(kind, 0) + count
    return [rows[g] for g in sorted(rows)]


def run(args: argparse.Namespace) -> dict[str, Any]:
    started = time.perf_counter()
    pp_index = json.loads(args.pp4av_index.read_text(encoding="utf-8"))
    wider_index = json.loads(args.wider_index.read_text(encoding="utf-8"))
    pp_dir = Path(pp_index["dataset_dir"])
    wider_dir = Path(wider_index["dataset_dir"])
    pp_items = [i for i in pp_index["images"] if i["split"] in {"dev", "test"}]
    wider_items = wider_index["images"]

    pp_hash, kept_pp = _hash_all(pp_dir, pp_items)
    w_hash, kept_w = _hash_all(wider_dir, wider_items)
    pp_arr = np.array(pp_hash, dtype=np.uint64)
    w_arr = np.array(w_hash, dtype=np.uint64)

    def name(item: dict[str, Any]) -> str:
        return f"{item['group']}/{Path(item['image']).name}"

    # (a) dev-test w PP4AV
    dev_idx = [k for k, i in enumerate(kept_pp) if i["split"] == "dev"]
    test_idx = [k for k, i in enumerate(kept_pp) if i["split"] == "test"]
    pairs_a = close_pairs(pp_arr[dev_idx], pp_arr[test_idx], args.threshold)
    examples_a = sorted(pairs_a, key=lambda p: p[2])[:10]
    # macierz grup
    groups = sorted({i["group"] for i in kept_pp})
    matrix: dict[str, int] = {}
    for g1, g2 in combinations(groups, 2):
        a = [k for k, i in enumerate(kept_pp) if i["group"] == g1]
        b = [k for k, i in enumerate(kept_pp) if i["group"] == g2]
        matrix[f"{g1} | {g2}"] = len(close_pairs(pp_arr[a], pp_arr[b], args.threshold))
    # (b) PP4AV - WIDER
    pairs_b = close_pairs(pp_arr, w_arr, args.threshold)
    examples_b = sorted(pairs_b, key=lambda p: p[2])[:10]
    # ile par w obrębie jednej grupy (kontrola czułości: sąsiednie klatki powinny się wykrywać)
    within = 0
    for g in groups:
        idx = [k for k, i in enumerate(kept_pp) if i["group"] == g]
        within += len(close_pairs(pp_arr[idx], pp_arr[idx], args.threshold, same_set=True))

    record: dict[str, Any] = {
        "data": date.today().isoformat(),
        "maszyna": args.machine,
        "profil": "dev",
        "commit": _commit(),
        "probka": (
            f"PP4AV bez fisheye ({len(kept_pp)} obrazow, dev {len(dev_idx)} / "
            f"test {len(test_idx)}) "
            f"i WIDER FACE val ({len(kept_w)} obrazow)"
        ),
        "metryka": f"pary o odleglosci Hamminga dHash 8x8 <= {args.threshold}",
        "wynik": {
            "a_pp4av_dev_test": {
                "pary": len(pairs_a),
                "przyklady": [
                    {"dev": name(kept_pp[dev_idx[i]]), "test": name(kept_pp[test_idx[j]]), "d": d}
                    for i, j, d in examples_a
                ],
            },
            "b_pp4av_wider": {
                "pary": len(pairs_b),
                "przyklady": [
                    {"pp4av": name(kept_pp[i]), "wider": name(kept_w[j]), "d": d}
                    for i, j, d in examples_b
                ],
            },
            "pp4av_miedzy_grupami": matrix,
            "pp4av_pary_w_obrebie_grup": within,
            "grupy_pp4av": group_table(pp_index),
        },
        "liczebnosc_proby": {"pp4av": len(kept_pp), "wider_val": len(kept_w)},
        "uwagi": (
            "dHash 8x8 wykrywa tylko prawie identyczne obrazy (ten sam kadr, inne kodowanie); "
            "ciemne lub jednolite kadry moga dawac falszywe pary; brak par nie dowodzi "
            "niezaleznosci tras (inne klatki tej samej trasy nie sa wykrywane)"
        ),
        "czas_s": round(time.perf_counter() - started, 1),
    }
    return record


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    conv = PUBLIC / "converted"
    ap.add_argument("--pp4av-index", type=Path, default=conv / "pp4av" / "index.json")
    ap.add_argument("--wider-index", type=Path, default=conv / "wider_face_val" / "index.json")
    ap.add_argument("--threshold", type=int, default=5)
    ap.add_argument("--machine", required=True, choices=["laptop-cpu", "rtx3060ti"])
    ap.add_argument("--output-dir", type=Path, default=POMIARY)
    args = ap.parse_args(argv)
    for path in (args.pp4av_index, args.wider_index):
        if not path.is_file():
            print(f"Brak {path.name}: uruchom scripts/import_public_dataset.py.", file=sys.stderr)
            return 1
    record = run(args)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    out = args.output_dir / f"{record['data']}_{args.machine}_pp4av_wider_duplikaty.json"
    out.write_text(
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    wynik = record["wynik"]
    print(f"(a) PP4AV dev-test: {wynik['a_pp4av_dev_test']['pary']} par")
    print(f"(b) PP4AV - WIDER val: {wynik['b_pp4av_wider']['pary']} par")
    print(f"Zapisano: {out.name} ({record['czas_s']} s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
