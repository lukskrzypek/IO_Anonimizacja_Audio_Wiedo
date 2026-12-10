"""Wykrywanie danych osobowych w słowach z ASR (PL/EN): reguły + prosty NER oparty na kontekście.

Zwraca zakresy słów (indeksy), czasy liczy pipeline. Nic tu nie jest logowane.

DO DOPRACOWANIA (świadome ograniczenia wersji 0.1):
- Fleksja polska: imiona/nazwiska w przypadkach zależnych ("Janowi Kowalskiemu") łapiemy tylko
  po wyzwalaczach kontekstowych i wielkiej literze; brak lematyzacji (np. morfeusz2/spaCy).
- Samo nazwisko lub samo imię bez wyzwalacza ("Kowalski powiedział") nie jest wykrywane.
  Pełny NER (spaCy pl_core_news / en_core_web) zwiększyłby recall, ale to ciężka zależność.
- Wszystko opiera się na wielkich literach z Whispera; przy transkrypcji bez kapitalizacji
  recall imion/adresów spada. Słownik imion jest mały (kilkadziesiąt pozycji na język).
- Liczby słowne wypowiedziane po polsku ("sześćset sto dwadzieścia") nie są składane; obsługujemy
  cyfry cyframi ("600 123 456") i cyfry po jednej ("sześć zero zero ...").
- Adresy: ulica + numer (PL), numer + ulica (EN), kod pocztowy PL. Brak miast, regionów, UK/US zip.
- Tablice rejestracyjne wypowiadane głosem i numery dokumentów poza zakresem (to inne moduły).
- Progi pewności są heurystyczne; do kalibracji na prawdziwych nagraniach klienta.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .asr import Word

MAX_GAP_MS = 1500  # przerwa przerywająca ciąg cyfr

_PUNCT = ' \t\n,.;:!?"„”“()[]{}…«»'


@dataclass(frozen=True)
class Span:
    first: int
    last: int  # włącznie
    label: str
    conf: float


# --- narzędzia ---------------------------------------------------------------------------------
def _clean(text: str) -> str:
    return text.replace("’", "'").strip(_PUNCT)


def _is_cap(tok: str) -> bool:
    return (
        len(tok) >= 2
        and tok[0].isupper()
        and not tok.isupper()
        and re.fullmatch(r"[^\W\d_]+(-[^\W\d_]+)?", tok) is not None
    )


_SPOKEN_DIGITS = {
    "zero": "0", "jeden": "1", "jedna": "1", "dwa": "2", "dwie": "2", "trzy": "3",
    "cztery": "4", "pięć": "5", "piec": "5", "sześć": "6", "szesc": "6", "siedem": "7",
    "osiem": "8", "dziewięć": "9", "dziewiec": "9",
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9",
}  # fmt: skip


def _digits_of(tok: str) -> str | None:
    c = re.sub(r"[()\-]", "", _clean(tok))
    if re.fullmatch(r"\+?\d+", c):
        return c.lstrip("+")
    return _SPOKEN_DIGITS.get(c.lower())


def _pesel_valid(d: str) -> bool:
    if len(d) != 11 or not d.isdigit():
        return False
    w = (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)
    return (10 - sum(int(a) * b for a, b in zip(d, w, strict=False)) % 10) % 10 == int(d[10])


_PHONE_CTX = {
    "numer", "numerze", "telefon", "telefonu", "tel", "komórka", "komorka", "komórki", "kontakt",
    "dzwoń", "dzwon", "zadzwoń", "zadzwon", "phone", "number", "call", "mobile", "cell", "contact",
}  # fmt: skip


# --- cyfry: telefon, PESEL ------------------------------------------------------------------
def _digit_runs(words: list[Word], toks: list[str], language: str) -> list[Span]:
    spans: list[Span] = []
    i, n = 0, len(words)
    while i < n:
        d = _digits_of(toks[i])
        if d is None:
            i += 1
            continue
        j, digits = i, d
        while (
            j + 1 < n
            and _digits_of(toks[j + 1]) is not None
            and words[j + 1].start_ms - words[j].end_ms <= MAX_GAP_MS
        ):
            j += 1
            digits += _digits_of(toks[j]) or ""
        ctx = [t.lower() for t in toks[max(0, i - 4) : i]]
        pesel_ctx = "pesel" in ctx
        phone_ctx = any(t in _PHONE_CTX for t in ctx)
        L = len(digits)
        label, conf = None, 0.0
        if L == 11 and _pesel_valid(digits):
            label, conf = "pesel", 0.99
        elif pesel_ctx and 9 <= L <= 13:
            label, conf = "pesel", 0.85
        elif L == 11 and digits.startswith("48"):
            label, conf = "phone", 0.9
        elif L == 11 and digits.startswith("1") and language == "en":
            label, conf = "phone", 0.9
        elif L == 11:
            label, conf = "pesel", 0.6
        elif 9 <= L <= 15:
            label, conf = "phone", 0.9
        elif 7 <= L <= 8 and phone_ctx:
            label, conf = "phone", 0.7
        if label:
            spans.append(Span(i, j, label, conf))
        i = j + 1
    return spans


# --- e-mail ------------------------------------------------------------------------------------
_AT_WORDS = {"małpa", "malpa", "małpka", "at", "monkey"}
_DOT_WORDS = {"kropka", "dot", "punkt"}
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")


def _piece(tok: str) -> bool:
    c = _clean(tok).lower()
    return bool(re.fullmatch(r"[\w][\w.\-]*", c)) and c not in _AT_WORDS and c not in _DOT_WORDS


def _emails(words: list[Word], toks: list[str]) -> list[Span]:
    spans: list[Span] = []
    n = len(toks)
    for i, t in enumerate(toks):
        if "@" in t:
            lo = i - 1 if t.startswith("@") and i > 0 else i
            hi = i + 1 if t.endswith("@") and i + 1 < n else i
            spans.append(Span(lo, hi, "email", 0.95))
            continue
        if _clean(t).lower() not in _AT_WORDS or i == 0 or i + 1 >= n:
            continue
        lo = i - 1
        if not _piece(toks[lo]):
            continue
        while lo - 2 >= 0 and _clean(toks[lo - 1]).lower() in _DOT_WORDS and _piece(toks[lo - 2]):
            lo -= 2
        if not _piece(toks[i + 1]):
            continue
        hi = i + 1
        dots = "." in _clean(toks[hi])
        while hi + 2 < n and _clean(toks[hi + 1]).lower() in _DOT_WORDS and _piece(toks[hi + 2]):
            hi += 2
            dots = True
        if dots:
            spans.append(Span(lo, hi, "email", 0.9))
    return spans


# --- imiona i nazwiska -------------------------------------------------------------------------
_FIRST_NAMES = {
    # PL
    "jan", "anna", "piotr", "katarzyna", "krzysztof", "małgorzata", "andrzej", "agnieszka",
    "tomasz", "barbara", "paweł", "ewa", "michał", "magdalena", "marcin", "joanna", "marek",
    "monika", "grzegorz", "aleksandra", "łukasz", "natalia", "adam", "karolina", "jakub",
    "justyna", "mateusz", "beata", "rafał", "dorota", "wojciech", "marta", "stanisław",
    "zofia", "kamil", "julia", "maciej", "weronika", "bartosz", "iwona", "dawid", "ilona",
    # EN
    "john", "mary", "james", "patricia", "robert", "jennifer", "michael", "linda", "william",
    "elizabeth", "david", "susan", "richard", "jessica", "joseph", "sarah", "thomas", "karen",
    "daniel", "nancy", "matthew", "lisa", "anthony", "emily", "andrew", "olivia", "peter",
    "emma", "steven", "laura", "kevin", "alice", "brian", "helen", "george", "jane", "paul",
}  # fmt: skip
_STRONG = [
    ("nazywam", "się"), ("nazywam", "sie"), ("nazywa", "się"), ("nazywa", "sie"),
    ("mam", "na", "imię"), ("mam", "na", "imie"), ("imię", "i", "nazwisko"),
    ("moje", "nazwisko"), ("moje", "imię"),
    ("my", "name", "is"), ("my", "name's"), ("name", "is"), ("call", "me"),
    ("i", "am", "called"), ("my", "surname", "is"), ("my", "last", "name", "is"),
]  # fmt: skip
_WEAK = [("jestem",), ("i", "am"), ("i'm",), ("this", "is")]
_TITLES = {
    "pan",
    "pani",
    "panem",
    "panią",
    "panie",
    "mr",
    "mrs",
    "ms",
    "miss",
    "dr",
    "doktor",
    "prof",
}
_FILLERS = {"to", "jest", "is"}


def _match(lower: list[str], i: int, pattern: tuple[str, ...]) -> bool:
    return tuple(lower[i : i + len(pattern)]) == pattern


def _caps(toks: list[str], k: int, limit: int) -> int:
    """Liczba kolejnych wyrazów z wielkiej litery od k (maks. limit)."""
    c = 0
    while k + c < len(toks) and c < limit and _is_cap(toks[k + c]):
        c += 1
    return c


def _names(toks: list[str]) -> list[Span]:
    lower = [t.lower() for t in toks]
    n = len(toks)
    spans: list[Span] = []
    for i in range(n):
        for pat in _STRONG:
            if _match(lower, i, pat):
                k = i + len(pat)
                if k < n and lower[k] in _FILLERS:
                    k += 1
                c = _caps(toks, k, 2)
                if c:
                    spans.append(Span(k, k + c - 1, "name", 0.85))
        for pat in _WEAK:
            if _match(lower, i, pat):
                k = i + len(pat)
                c = _caps(toks, k, 2)
                if c and (lower[k] in _FIRST_NAMES or c == 2):
                    spans.append(
                        Span(k, k + c - 1, "name", 0.7 if lower[k] in _FIRST_NAMES else 0.5)
                    )
        if lower[i] in _TITLES and i + 1 < n:
            c = _caps(toks, i + 1, 2)
            if c:
                spans.append(Span(i + 1, i + c, "name", 0.7))
        if _is_cap(toks[i]) and lower[i] in _FIRST_NAMES and i + 1 < n and _is_cap(toks[i + 1]):
            spans.append(Span(i, i + 1, "name", 0.6))
    return spans


# --- adresy ------------------------------------------------------------------------------------
_PL_STREET = {
    "ulica", "ulicy", "ulicę", "ulice", "ulicą", "ul", "aleja", "alei", "aleję", "aleje", "al",
    "plac", "placu", "pl", "osiedle", "osiedlu", "os",
}  # fmt: skip
_EN_SUFFIX = {
    "street", "st", "road", "rd", "avenue", "ave", "lane", "ln", "drive", "boulevard", "blvd",
    "way", "court", "square", "place",
}  # fmt: skip
_HOUSE_NO = re.compile(r"\d+[A-Za-z]?(/\d+[A-Za-z]?)?")
_FLAT_WORDS = {"m", "mieszkanie", "lok", "lokal", "apartment", "flat"}


def _addresses(toks: list[str]) -> list[Span]:
    clean = [_clean(t) for t in toks]
    lower = [c.lower() for c in clean]
    n = len(toks)
    spans: list[Span] = []
    for i in range(n):
        # PL: ulica + 1-3 człony nazwy + numer domu (+ mieszkanie)
        if lower[i] in _PL_STREET and i + 1 < n:
            k, names = i + 1, 0
            while k < n and names < 3:
                if _is_cap(clean[k]) or (
                    re.fullmatch(r"\d{1,2}", clean[k]) and k + 1 < n and _is_cap(clean[k + 1])
                ):
                    k += 1
                    names += 1
                else:
                    break
            if names:
                if k < n and _HOUSE_NO.fullmatch(clean[k]):
                    last = k
                    if (
                        k + 2 < n
                        and lower[k + 1] in _FLAT_WORDS
                        and _HOUSE_NO.fullmatch(clean[k + 2])
                    ):
                        last = k + 2
                    spans.append(Span(i, last, "address", 0.85))
                else:
                    spans.append(Span(i, k - 1, "address", 0.55))
        # EN: numer + 1-3 wyrazy z wielkiej litery + Street/Road/...
        if _HOUSE_NO.fullmatch(clean[i]):
            k = i + 1
            while k < n and k - i <= 3 and _is_cap(clean[k]) and lower[k] not in _EN_SUFFIX:
                k += 1
            if k > i + 1 and k < n and lower[k] in _EN_SUFFIX:
                spans.append(Span(i, k, "address", 0.8))
        # kod pocztowy PL (+ miejscowość)
        if re.fullmatch(r"\d{2}-\d{3}", clean[i]):
            spans.append(
                Span(i, i + 1 if i + 1 < n and _is_cap(clean[i + 1]) else i, "address", 0.7)
            )
    return spans


# --- API ---------------------------------------------------------------------------------------
def find_pii(words: list[Word], language: str = "pl") -> list[Span]:
    """Zakresy słów z danymi osobowymi. Przy nakładaniu wygrywa dłuższy, potem pewniejszy."""
    toks = [_clean(w.text) for w in words]
    cands = (
        _digit_runs(words, toks, language) + _emails(words, toks) + _names(toks) + _addresses(toks)
    )
    cands.sort(key=lambda s: (-(s.last - s.first), -s.conf, s.first))
    taken: list[Span] = []
    for s in cands:
        if all(s.last < t.first or s.first > t.last for t in taken):
            taken.append(s)
    return sorted(taken, key=lambda s: s.first)
