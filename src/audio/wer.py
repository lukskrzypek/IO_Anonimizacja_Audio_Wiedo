"""WER (word error rate) z normalizacją tekstu; bez zależności zewnętrznych."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class WerResult:
    wer: float | None  # None, gdy referencja jest pusta
    substitutions: int
    deletions: int
    insertions: int
    ref_words: int

    @property
    def errors(self) -> int:
        return self.substitutions + self.deletions + self.insertions


def normalize(text: str) -> list[str]:
    """NFC, małe litery, bez interpunkcji (apostrofy wewnątrz słów zostają)."""
    t = unicodedata.normalize("NFC", text).casefold().replace("’", "'")
    t = re.sub(r"[^\w\s']", " ", t)
    t = re.sub(r"(?<!\w)'|'(?!\w)", " ", t)
    return t.split()


def wer(reference: str, hypothesis: str, *, do_normalize: bool = True) -> WerResult:
    ref = normalize(reference) if do_normalize else reference.split()
    hyp = normalize(hypothesis) if do_normalize else hypothesis.split()
    # wiersz DP: (koszt, S, D, I)
    prev = [(j, 0, 0, j) for j in range(len(hyp) + 1)]
    for i, r in enumerate(ref, start=1):
        cur = [(i, 0, i, 0)]
        for j, h in enumerate(hyp, start=1):
            c, s, d, ins = prev[j - 1]
            best = (c, s, d, ins) if r == h else (c + 1, s + 1, d, ins)
            c2, s2, d2, i2 = prev[j]
            if c2 + 1 < best[0]:
                best = (c2 + 1, s2, d2 + 1, i2)
            c3, s3, d3, i3 = cur[j - 1]
            if c3 + 1 < best[0]:
                best = (c3 + 1, s3, d3, i3 + 1)
            cur.append(best)
        prev = cur
    _, s, d, i = prev[-1]
    n = len(ref)
    return WerResult((s + d + i) / n if n else None, s, d, i, n)
