"""Wykrywanie danych osobowych w słowach z ASR (PL/EN): reguły, liczebniki, słownik imion.

Zwraca zakresy słów (indeksy), czasy i margines liczy pipeline. Nic tu nie jest logowane.

Znane luki:
- Brak NER: samo nazwisko bez tytułu lub wyzwalacza ("Kowalski powiedział") i imiona spoza
  słownika bez wyzwalacza nie są wykrywane.
- Odmiana imion jest przybliżona (obcinanie końcówek); nazwiska poznajemy po wielkiej literze.
- Liczebniki porządkowe ("piątego"), "tysiąc"/"thousand" w numerach i liczby po milionie
  nie są składane w numery.
- Ciąg 9-15 cyfr bez jednostki po nim (np. numer faktury) jest traktowany jak telefon.
- Adres bez słowa kluczowego ulicy i bez "mieszkam"/"adres" (PL) nie jest wykrywany.
- Progi pewności są heurystyczne; do kalibracji na prawdziwych nagraniach.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .asr import Word

MAX_GAP_MS = 1500  # przerwa przerywająca ciąg cyfr
_PHONE_DIGITS = (9, 15)
_SHORT_PHONE_DIGITS = (7, 8)  # tylko z kontekstem telefonu
_PESEL_DIGITS = 11
_PESEL_CTX_DIGITS = (9, 13)  # z kontekstem "PESEL": ASR gubi lub dubluje cyfry
_CTX_WORDS = 6  # ile słów wstecz szukamy kontekstu
_NAMES_FILE = Path(__file__).with_name("data") / "first_names.txt"

_PUNCT = ' \t\n,.;:!?"„”“()[]{}…«»'
_SENTENCE_END = (".", "!", "?", "…")


@dataclass(frozen=True)
class Span:
    first: int
    last: int  # włącznie
    label: str
    conf: float


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


# --- narzędzia ---------------------------------------------------------------------------------
def _clean(text: str) -> str:
    return unicodedata.normalize("NFC", text).replace("’", "'").strip(_PUNCT)


def _is_cap(tok: str) -> bool:
    return (
        len(tok) >= 2
        and tok[0].isupper()
        and not tok.isupper()
        and re.fullmatch(r"[^\W\d_]+([-'][^\W\d_]+)?", tok) is not None
    )


def _ends_sentence(word: Word) -> bool:
    return word.text.rstrip('"”)').endswith(_SENTENCE_END)


# --- liczebniki --------------------------------------------------------------------------------
_UNITS = {
    "zero": 0, "jeden": 1, "jedna": 1, "dwa": 2, "dwie": 2, "trzy": 3, "cztery": 4, "pięć": 5,
    "piec": 5, "sześć": 6, "szesc": 6, "siedem": 7, "osiem": 8, "dziewięć": 9, "dziewiec": 9,
    "oh": 0, "nought": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9,
}  # fmt: skip
_TEENS = {
    "dziesięć": 10, "jedenaście": 11, "dwanaście": 12, "trzynaście": 13, "czternaście": 14,
    "piętnaście": 15, "szesnaście": 16, "siedemnaście": 17, "osiemnaście": 18,
    "dziewiętnaście": 19, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}  # fmt: skip
_TENS = {
    "dwadzieścia": 20, "trzydzieści": 30, "czterdzieści": 40, "pięćdziesiąt": 50,
    "sześćdziesiąt": 60, "siedemdziesiąt": 70, "osiemdziesiąt": 80, "dziewięćdziesiąt": 90,
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}  # fmt: skip
_HUNDREDS = {
    "sto": 100, "dwieście": 200, "trzysta": 300, "czterysta": 400, "pięćset": 500,
    "sześćset": 600, "siedemset": 700, "osiemset": 800, "dziewięćset": 900,
}  # fmt: skip
_REPEAT = {"double": 2, "triple": 3}
_NUMBER_JOINERS = _words("plus + - – myślnik dash")


def _digits_of(tok: str) -> str | None:
    """Cyfry pojedynczego tokenu (zapis cyfrowy albo jedna cyfra słownie)."""
    c = re.sub(r"[()\-–]", "", _clean(tok))
    if re.fullmatch(r"\+?\d+", c):
        return c.lstrip("+")
    value = _UNITS.get(c.lower())
    return None if value is None else str(value)


def _atom(tok: str) -> tuple[str, int] | None:
    """(rodzaj, wartość) dla jednego członu liczebnika."""
    for kind, table in (("unit", _UNITS), ("teen", _TEENS), ("tens", _TENS), ("hund", _HUNDREDS)):
        if tok in table:
            return kind, table[tok]
    return None


def _number_at(low: list[str], i: int) -> tuple[str, int] | None:
    """Jedna liczba od pozycji i: (cyfry, ile tokenów zużyto) albo None."""
    tok = low[i]
    digits = re.sub(r"[()\-–.]", "", tok)
    if re.fullmatch(r"\+?\d+", digits):
        return digits.lstrip("+"), 1
    if tok in _REPEAT and i + 1 < len(low):
        one = "0" if low[i + 1] == "o" else _digits_of(low[i + 1])
        return (one * _REPEAT[tok], 2) if one and len(one) == 1 else None
    parts = [_atom(p) for p in tok.split("-")]
    if len(parts) == 2 and parts[0] and parts[1] and (parts[0][0], parts[1][0]) == ("tens", "unit"):
        return str(parts[0][1] + parts[1][1]), 1
    atom = _atom(tok)
    if atom is None:
        return None
    kind, value = atom
    used = 1

    def peek() -> tuple[str, int] | None:
        return _atom(low[i + used]) if i + used < len(low) else None

    if kind == "unit" and value and i + 1 < len(low) and low[i + 1] == "hundred":
        kind, value, used = "hund", value * 100, 2
    nxt = peek()
    if kind == "hund" and nxt and nxt[0] != "hund" and nxt[1]:
        kind = nxt[0]
        value += nxt[1]
        used += 1
        nxt = peek()
    if kind == "tens" and nxt and nxt[0] == "unit" and nxt[1]:
        value += nxt[1]
        used += 1
    return str(value), used


@dataclass(frozen=True)
class _Run:
    first: int
    last: int
    digits: str


def _runs(words: list[Word], low: list[str]) -> list[_Run]:
    """Ciągi kolejnych liczb (cyframi lub słowami) bez długiej przerwy."""
    runs: list[_Run] = []
    i, n = 0, len(low)
    while i < n:
        hit = _number_at(low, i)
        if hit is None:
            i += 1
            continue
        first, digits, last = i, hit[0], i + hit[1] - 1
        k = last + 1
        while k < n and words[k].start_ms - words[k - 1].end_ms <= MAX_GAP_MS:
            nxt = ("0", 1) if low[k] == "o" else _number_at(low, k)
            if nxt is None:
                if low[k] not in _NUMBER_JOINERS:
                    break
                k += 1
                continue
            digits += nxt[0]
            last = k + nxt[1] - 1
            k = last + 1
        if first > 0 and low[first - 1] in ("plus", "+"):
            first -= 1
        runs.append(_Run(first, last, digits))
        i = last + 1
    return runs


# --- telefon, PESEL ----------------------------------------------------------------------------
_PHONE_CTX = _words(
    "numer numerze telefon telefonu tel komórka komorka komórki komórkę kontakt dzwoń dzwon "
    "zadzwoń zadzwon dzwonić phone number call mobile cell contact ring text reach"
)
_AMOUNT_AFTER = _words(
    "zł złotych złote złoty euro dolarów funtów procent osób ludzi mieszkańców sztuk metrów "
    "kilometrów ton dollars pounds euros percent people residents units meters miles "
    "tysięcy tysiące tysiąc milionów miliony miliardów thousand million billion"
)


def _pesel_valid(d: str) -> bool:
    if len(d) != _PESEL_DIGITS or not d.isdigit():
        return False
    w = (1, 3, 7, 9, 1, 3, 7, 9, 1, 3)
    return (10 - sum(int(a) * b for a, b in zip(d, w, strict=False)) % 10) % 10 == int(d[10])


def _between(value: int, bounds: tuple[int, int]) -> bool:
    return bounds[0] <= value <= bounds[1]


def _classify(digits: str, ctx: list[str], language: str) -> tuple[str, float] | None:
    """Reguła PESEL: każdy ciąg 11 cyfr wyciszamy, także przy błędnej sumie kontrolnej, bo ASR
    myli cyfry. Suma i słowo "PESEL" wpływają tylko na etykietę i pewność. Bez nich 11 cyfr
    po słowie telefonicznym albo zaczynających się od 48 (PL) lub 1 (EN) to telefon. Po "PESEL"
    wystarczy 9-13 cyfr (zgubione lub zdublowane)."""
    length = len(digits)
    if length == _PESEL_DIGITS and _pesel_valid(digits):
        return "pesel", 0.99
    if "pesel" in ctx and _between(length, _PESEL_CTX_DIGITS):
        return "pesel", 0.85
    if length == _PESEL_DIGITS:
        if "pesel" not in ctx and _PHONE_CTX.intersection(ctx):
            return "phone", 0.8
        prefix = "1" if language == "en" else "48"
        return ("phone", 0.9) if digits.startswith(prefix) else ("pesel", 0.6)
    if _between(length, _PHONE_DIGITS):
        return "phone", 0.9
    if _between(length, _SHORT_PHONE_DIGITS) and _PHONE_CTX.intersection(ctx):
        return "phone", 0.7
    return None


def _numbers(words: list[Word], low: list[str], language: str) -> list[Span]:
    spans: list[Span] = []
    for run in _runs(words, low):
        ctx = low[max(0, run.first - _CTX_WORDS) : run.first]
        after = low[run.last + 1] if run.last + 1 < len(low) else ""
        if after in _AMOUNT_AFTER and not _PHONE_CTX.intersection(ctx):
            continue
        result = _classify(run.digits, ctx, language)
        if result:
            spans.append(Span(run.first, run.last, *result))
    return spans


# --- e-mail ------------------------------------------------------------------------------------
_AT_WORDS = _words("małpa malpa małpka at monkey")
_DOT_WORDS = _words("kropka dot punkt")
_LOCAL_JOINERS = _DOT_WORDS | _words("podkreślnik underscore myślnik dash minus hyphen")
_NOT_LOCAL = _words("me look looking available more us it them online website page docs info")


def _piece(tok: str) -> bool:
    return (
        re.fullmatch(r"\w[\w.+\-]*", tok) is not None
        and tok not in _AT_WORDS
        and tok not in _DOT_WORDS
    )


def _emails(low: list[str]) -> list[Span]:
    spans: list[Span] = []
    n = len(low)
    for i, t in enumerate(low):
        if "@" in t:
            lo = i - 1 if t.startswith("@") and i > 0 else i
            hi = i + 1 if t.endswith("@") and i + 1 < n else i
        elif t in _AT_WORDS and 0 < i < n - 1 and _piece(low[i - 1]) and _piece(low[i + 1]):
            if low[i - 1] in _NOT_LOCAL:
                continue
            lo, hi = i - 1, i + 1
        else:
            continue
        while lo - 2 >= 0 and low[lo - 1] in _LOCAL_JOINERS and _piece(low[lo - 2]):
            lo -= 2
        while hi + 2 < n and low[hi + 1] in _LOCAL_JOINERS and _piece(low[hi + 2]):
            hi += 2
        domain = " ".join(low[i : hi + 1])
        if "@" in t or "." in domain or _DOT_WORDS.intersection(low[i + 1 : hi + 1]):
            spans.append(Span(lo, hi, "email", 0.9))
    return spans


# --- imiona i nazwiska -------------------------------------------------------------------------
def _load_names() -> frozenset[str]:
    lines = _NAMES_FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(
        unicodedata.normalize("NFC", ln.strip()).lower()
        for ln in lines
        if ln.strip() and not ln.startswith("#")
    )


_FIRST_NAMES = _load_names()
_PL_ENDINGS = ("owi", "em", "ie", "ą", "ę", "y", "i", "a", "u", "o")

_STRONG = [
    tuple(p.split())
    for p in (
        "nazywam się", "nazywam sie", "nazywa się", "nazywa sie", "mam na imię", "mam na imie",
        "imię i nazwisko", "moje nazwisko", "moje imię", "my name is", "my name's", "name is",
        "call me", "i am called", "my surname is", "my last name is",
    )
]  # fmt: skip
_SELF = [("jestem",), ("z", "tej", "strony"), ("i", "am"), ("i'm",), ("tu",)]
_DICT_ONLY = [("this", "is"), ("it's",), ("rozmawiam", "z")]
_TITLES = _words(
    "pan pani pana panu panem panią panie państwo państwa mr mrs ms miss dr doktor doktora "
    "prof profesor redaktor mister"
)
_FILLERS = _words("to jest is was - –")
_NOT_NAME = _words(
    "bóg premier prezydent minister burmistrz wójt redaktor dyrektor doktor mecenas poseł "
    "senator the a an i and but so not very happy glad here there sorry sure new good fine "
    "from in on at to of for with monday tuesday wednesday thursday friday saturday sunday "
    "january february march april may june july august september october november december "
    "w z na do od po za o u czy nie tak bardzo że to jest dzisiaj jutro wczoraj"
)


def _is_first_name(tok: str) -> bool:
    """Imię ze słownika, także w typowym przypadku zależnym ("Janowi", "Annę")."""
    low = tok.lower().removesuffix("'s")
    if low in _FIRST_NAMES:
        return True
    for ending in _PL_ENDINGS:
        stem = low.removesuffix(ending)
        if stem != low and len(stem) >= 3 and (stem in _FIRST_NAMES or stem + "a" in _FIRST_NAMES):
            return True
    return False


def _name_like(tok: str) -> bool:
    return _is_cap(tok) and tok.lower() not in _NOT_NAME


def _name_run(words: list[Word], toks: list[str], k: int, limit: int = 3) -> int:
    """Liczba kolejnych słów wyglądających na imię/nazwisko od k (w obrębie zdania)."""
    count = 0
    while k + count < len(toks) and count < limit and _name_like(toks[k + count]):
        count += 1
        if _ends_sentence(words[k + count - 1]) or words[k + count - 1].text.endswith(","):
            break
    return count


def _names(words: list[Word], toks: list[str], low: list[str]) -> list[Span]:
    spans: list[Span] = []
    n = len(toks)

    def after(i: int, pat: tuple[str, ...]) -> int | None:
        if tuple(low[i : i + len(pat)]) != pat:
            return None
        k = i + len(pat)
        while k < n and low[k] in _FILLERS:
            k += 1
        return k if k < n else None

    for i in range(n):
        for pat in _STRONG:
            k = after(i, pat)
            if k is None:
                continue
            count = _name_run(words, toks, k)
            if count:
                spans.append(Span(k, k + count - 1, "name", 0.85))
            elif _is_first_name(toks[k]):  # ASR bez wielkich liter
                spans.append(Span(k, min(k + 1, n - 1), "name", 0.6))
        for pat in _SELF + _DICT_ONLY:
            k = after(i, pat)
            if k is None:
                continue
            count = _name_run(words, toks, k)
            if count and (_is_first_name(toks[k]) or (count >= 2 and pat in _SELF)):
                spans.append(Span(k, k + count - 1, "name", 0.7))
        if low[i] in _TITLES and i + 1 < n:
            count = _name_run(words, toks, i + 1)
            if count:
                spans.append(Span(i + 1, i + count, "name", 0.7))
        if _name_like(toks[i]) and _is_first_name(toks[i]) and not words[i].text.endswith(","):
            count = 0 if _ends_sentence(words[i]) else _name_run(words, toks, i + 1, 2)
            if count:
                spans.append(Span(i, i + count, "name", 0.6))
    return spans


# --- adresy ------------------------------------------------------------------------------------
_PL_STREET = _words(
    "ulica ulicy ulicę ulicą ul aleja alei aleję aleje al alejach plac placu pl "
    "osiedle osiedlu os rondo rondzie"
)
_PL_HOME = _words("mieszkam mieszkamy mieszka adres adresem zameldowany zameldowana")
_PL_PREP = _words("na przy w pod to")
_EN_SUFFIX = _words(
    "street st road rd avenue ave lane ln drive boulevard blvd way court square place close "
    "crescent terrace gardens grove row hill walk"
)
_FLAT_WORDS = _words("m mieszkanie mieszkania lok lokal apartment apt flat unit")
_HOUSE_FILLERS = _words("numer nr number / przez łamane na")
_POSTAL_CTX = _words("kod pocztowy adres zip postcode postal code")
_HOUSE_NO = re.compile(r"\d{1,4}[a-z]?([/-]\d{1,4}[a-z]?)?")
_POSTAL = re.compile(r"\d{2}-\d{3}")
_EN_POSTCODE = re.compile(r"[a-z]{1,2}\d[a-z\d]?")
_EN_POSTCODE_END = re.compile(r"\d[a-z]{2}")


def _house_end(low: list[str], k: int) -> int | None:
    """Indeks ostatniego słowa numeru domu zaczynającego się w k."""
    if k >= len(low):
        return None
    if _HOUSE_NO.fullmatch(low[k]):
        return k
    hit = _number_at(low, k)
    return None if hit is None else k + hit[1] - 1


def _with_flat(low: list[str], last: int) -> int:
    """Rozszerza adres o człony "łamane przez 3", "mieszkanie trzy", "flat 2"."""
    k = last + 1
    while k < len(low) and low[k] in _HOUSE_FILLERS | _FLAT_WORDS:
        k += 1
    if k == last + 1:
        return last
    end = _house_end(low, k)
    return last if end is None else _with_flat(low, end)


def _pl_streets(words: list[Word], toks: list[str], low: list[str]) -> list[Span]:
    spans: list[Span] = []
    n = len(low)
    for i, tok in enumerate(low):
        if tok in _PL_STREET:
            start = i
            name_start = i + 1
        elif tok in _PL_HOME:
            name_start = i + 1
            while name_start < n and low[name_start] in _PL_PREP:
                name_start += 1
            if name_start >= n or low[name_start] in _PL_STREET or not _is_cap(toks[name_start]):
                continue
            start = name_start
        else:
            continue
        k, house = name_start, None
        while k < n and k - name_start < 4:
            end = _house_end(low, k)
            # "ulica 3 Maja 5": liczba przed wielką literą należy do nazwy
            number_in_name = end is not None and end + 1 < n and _is_cap(toks[end + 1])
            if end is not None and k > name_start and not number_in_name:
                house = end
                break
            if k > name_start and _ends_sentence(words[k - 1]):
                break
            k += 1
        capital = any(_is_cap(t) for t in toks[name_start : min(k, n)])
        stated = any(t in _PL_HOME for t in low[max(0, i - _CTX_WORDS) : i + 1])
        if house is not None and (capital or stated):
            spans.append(Span(start, _with_flat(low, house), "address", 0.85))
        elif tok in _PL_STREET and name_start < n and _is_cap(toks[name_start]):
            last = name_start
            while last + 1 < n and _is_cap(toks[last + 1]) and not _ends_sentence(words[last]):
                last += 1
            spans.append(Span(start, last, "address", 0.55))
    return spans


def _en_streets(toks: list[str], low: list[str]) -> list[Span]:
    spans: list[Span] = []
    n = len(low)
    i = 0
    while i < n:
        end = _house_end(low, i)
        if end is None:
            i += 1
            continue
        k = end + 1
        while k < n and k - end <= 3 and _is_cap(toks[k]) and low[k] not in _EN_SUFFIX:
            k += 1
        if k > end + 1 and k < n and low[k] in _EN_SUFFIX:  # nazwa ulicy + rodzaj
            start = i
            if i >= 2 and low[i - 2] in _FLAT_WORDS and _house_end(low, i - 1) == i - 1:
                start = i - 2
            spans.append(Span(start, _with_flat(low, k), "address", 0.8))
        i = end + 1
    return spans


def _postal_codes(toks: list[str], low: list[str], streets: list[Span]) -> list[Span]:
    spans: list[Span] = []
    n = len(low)
    after_street = {s.last + 1 for s in streets}
    for i in range(n):
        last = None
        if _POSTAL.fullmatch(low[i]):
            last = i
        elif (
            _EN_POSTCODE.fullmatch(low[i]) and i + 1 < n and _EN_POSTCODE_END.fullmatch(low[i + 1])
        ):
            last = i + 1
        else:
            first = _number_at(low, i)
            context = i in after_street or _POSTAL_CTX.intersection(low[max(0, i - 4) : i])
            if context and first and len(first[0]) == 2 and i + first[1] < n:
                second = _number_at(low, i + first[1])
                if second and len(second[0]) == 3:
                    last = i + first[1] + second[1] - 1
        if last is None:
            continue
        if last + 1 < n and _name_like(toks[last + 1]):  # miejscowość
            last += 1
        spans.append(Span(i, last, "address", 0.7))
    return spans


def _addresses(words: list[Word], toks: list[str], low: list[str]) -> list[Span]:
    streets = _pl_streets(words, toks, low) + _en_streets(toks, low)
    return streets + _postal_codes(toks, low, streets)


# --- API ---------------------------------------------------------------------------------------
def _merge(candidates: list[Span]) -> list[Span]:
    """Scala nakładające się zakresy (suma). Etykieta i pewność: od najdłuższego składnika."""
    groups: list[list[Span]] = []
    end = -1
    for span in sorted(candidates, key=lambda s: (s.first, s.last)):
        if groups and span.first <= end:
            groups[-1].append(span)
        else:
            groups.append([span])
        end = max(end, span.last)
    merged: list[Span] = []
    for group in groups:
        main = max(group, key=lambda s: (s.last - s.first, s.conf))
        last = max(s.last for s in group)
        merged.append(Span(group[0].first, last, main.label, main.conf))
    return merged


def find_pii(words: list[Word], language: str = "pl") -> list[Span]:
    """Rozłączne zakresy słów z danymi osobowymi, w kolejności występowania."""
    toks = [_clean(w.text) for w in words]
    low = [t.lower() for t in toks]
    return _merge(
        _numbers(words, low, language)
        + _emails(low)
        + _names(words, toks, low)
        + _addresses(words, toks, low)
    )
