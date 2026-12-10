#!/usr/bin/env python3
"""Liczy WER dla pary (referencja, transkrypcja) i wypisuje wynik.

Przykłady:
    python scripts/eval_wer.py ref.txt hyp.txt
    python scripts/eval_wer.py "ala ma kota" "ala ma psa" --text
    python scripts/eval_wer.py ref.txt hyp.txt --json --max-wer 0.25   # kod wyjścia 1 powyżej progu
Normalizacja: małe litery, bez interpunkcji (wyłącz: --no-normalize).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from audio.wer import wer  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("reference", help="plik z referencją (albo tekst z --text)")
    ap.add_argument("hypothesis", help="plik z transkrypcją (albo tekst z --text)")
    ap.add_argument("--text", action="store_true", help="argumenty są tekstem, nie ścieżkami")
    ap.add_argument("--no-normalize", action="store_true")
    ap.add_argument("--json", action="store_true", help="wynik jako JSON")
    ap.add_argument("--max-wer", type=float, help="próg; powyżej niego kod wyjścia 1")
    a = ap.parse_args(argv)

    def load(x: str) -> str:
        return x if a.text else Path(x).read_text(encoding="utf-8")

    r = wer(load(a.reference), load(a.hypothesis), do_normalize=not a.no_normalize)
    if a.json:
        print(json.dumps({
            "wer": r.wer, "substitutions": r.substitutions, "deletions": r.deletions,
            "insertions": r.insertions, "ref_words": r.ref_words,
        }, ensure_ascii=False))  # fmt: skip
    elif r.wer is None:
        print(f"WER: n/a (pusta referencja), wstawień: {r.insertions}")
    else:
        print(
            f"WER: {r.wer * 100:.2f}% (S={r.substitutions} D={r.deletions} "
            f"I={r.insertions}, słów w referencji: {r.ref_words})"
        )
    return 1 if a.max_wer is not None and r.wer is not None and r.wer > a.max_wer else 0


if __name__ == "__main__":
    raise SystemExit(main())
