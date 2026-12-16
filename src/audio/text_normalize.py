"""Normalizacja tekstu przed liczeniem WER: NFC, małe litery, bez interpunkcji, liczby słownie.

Zamiana liczb (opcja `numbers`), taka sama dla referencji i transkrypcji:
- liczba do 999 999 999 jest czytana jako liczebnik ("15" -> "piętnaście"),
- numery są czytane cyfra po cyfrze (tak dyktują je ludzie i próbki TTS): ciąg z "+", ciąg
  od zera, blok od 7 cyfr, grupy łącznie od 9 cyfr oraz układ 3-4 ("555-0199"),
- grupy tysięcy ("2 500", "250 000", w EN "1,250") to jedna liczba,
- inne grupy ("32-600", "10:30") to osobne liczby,
- ułamki: "3,5" -> "trzy przecinek pięć", część po przecinku cyfra po cyfrze.
Nieobsługiwane: liczebniki porządkowe i odmiana przez przypadki, lata czytane parami w EN
("twenty twenty four"), "and" w EN, grupy dwucyfrowe w numerach ("sześćdziesiąt siedem").
"""

from __future__ import annotations

import re
import unicodedata

from core.errors import ValidationError

from .wer import normalize

_MAX_NUMBER = 999_999_999
_LONG_BLOCK = 7  # od tylu cyfr pojedynczy blok to numer
_LONG_GROUPS = 9  # od tylu cyfr łącznie grupy to numer
_SHORT_PHONE = [3, 4]


def _split(text: str) -> list[str]:
    return text.split()


_ONES = {
    "pl": _split(
        "zero jeden dwa trzy cztery pięć sześć siedem osiem dziewięć dziesięć jedenaście "
        "dwanaście trzynaście czternaście piętnaście szesnaście siedemnaście osiemnaście "
        "dziewiętnaście"
    ),
    "en": _split(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen "
        "fourteen fifteen sixteen seventeen eighteen nineteen"
    ),
}
_TENS = {
    "pl": _split(
        "dwadzieścia trzydzieści czterdzieści pięćdziesiąt sześćdziesiąt siedemdziesiąt "
        "osiemdziesiąt dziewięćdziesiąt"
    ),
    "en": _split("twenty thirty forty fifty sixty seventy eighty ninety"),
}
_PL_HUNDREDS = _split(
    "sto dwieście trzysta czterysta pięćset sześćset siedemset osiemset dziewięćset"
)
_PL_SCALES = (
    (1_000_000, ("milion", "miliony", "milionów")),
    (1000, ("tysiąc", "tysiące", "tysięcy")),
)
_EN_SCALES = ((1_000_000, "million"), (1000, "thousand"))
_SPECIAL = {"pl": ("plus", "przecinek", "procent"), "en": ("plus", "point", "percent")}

_EN_THOUSANDS = re.compile(r"(?<![\d,.])\d{1,3}(?:,\d{3})+(?![\d,])")
_DECIMAL = {
    "pl": re.compile(r"(?<![\d.,])(\d+)[.,](\d+)(?![.,]?\d)"),
    "en": re.compile(r"(?<![\d.,])(\d+)\.(\d+)(?![.,]?\d)"),
}
_GROUPS = re.compile(r"\+?\d+(?:[ -]\d+)*")
_THOUSAND_GROUPS = re.compile(r"\d{1,3}(?: \d{3})+")
_ORDINAL_SUFFIX = re.compile(r"(?:st|nd|rd|th)\b")


def _below_thousand(value: int, language: str) -> list[str]:
    words: list[str] = []
    hundreds, rest = divmod(value, 100)
    if hundreds:
        if language == "pl":
            words.append(_PL_HUNDREDS[hundreds - 1])
        else:
            words += [_ONES["en"][hundreds], "hundred"]
    if rest >= 20:
        words.append(_TENS[language][rest // 10 - 2])
        rest %= 10
    if rest:
        words.append(_ONES[language][rest])
    return words


def _pl_form(count: int, forms: tuple[str, str, str]) -> str:
    if count == 1:
        return forms[0]
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return forms[1]
    return forms[2]


def _number_words(value: int, language: str) -> list[str]:
    if value == 0:
        return [_ONES[language][0]]
    words: list[str] = []
    if language == "pl":
        for size, forms in _PL_SCALES:
            count, value = divmod(value, size)
            if count:
                words += _below_thousand(count, "pl") if count > 1 else []
                words.append(_pl_form(count, forms))
    else:
        for size, name in _EN_SCALES:
            count, value = divmod(value, size)
            if count:
                words += [*_below_thousand(count, "en"), name]
    return words + _below_thousand(value, language)


def _digit_words(digits: str, language: str) -> list[str]:
    return [_ONES[language][int(d)] for d in digits]


def _block_words(block: str, language: str) -> list[str]:
    """Pojedynczy blok cyfr: liczebnik albo numer czytany po cyfrze."""
    leading_zero = len(block) > 1 and block.startswith("0")
    if leading_zero or len(block) >= _LONG_BLOCK or int(block) > _MAX_NUMBER:
        return _digit_words(block, language)
    return _number_words(int(block), language)


def _groups_words(found: str, language: str) -> list[str]:
    parts = re.split(r"[ -]", found.lstrip("+"))
    joined = "".join(parts)
    if found.startswith("+"):
        return [_SPECIAL[language][0], *_digit_words(joined, language)]
    if len(parts) > 1:
        amount = _THOUSAND_GROUPS.fullmatch(found) and (
            len(joined) < _LONG_BLOCK or parts[-1] == "000"
        )
        if amount and int(joined) <= _MAX_NUMBER and not joined.startswith("0"):
            return _number_words(int(joined), language)
        if len(joined) >= _LONG_GROUPS or [len(p) for p in parts] == _SHORT_PHONE:
            return _digit_words(joined, language)
    return [word for part in parts for word in _block_words(part, language)]


def _spell_numbers(text: str, language: str) -> str:
    _, point, percent = _SPECIAL[language]

    def comma_thousands(match: re.Match[str]) -> str:
        value = int(match[0].replace(",", ""))
        if value > _MAX_NUMBER:
            return match[0]
        return f" {' '.join(_number_words(value, language))} "

    if language == "en":
        text = _EN_THOUSANDS.sub(comma_thousands, text)

    def decimal(match: re.Match[str]) -> str:
        words = [*_block_words(match[1], language), point, *_digit_words(match[2], language)]
        return f" {' '.join(words)} "

    def groups(match: re.Match[str]) -> str:
        if _ORDINAL_SUFFIX.match(match.string, match.end()):
            return match[0]
        return f" {' '.join(_groups_words(match[0], language))} "

    text = _DECIMAL[language].sub(decimal, text)
    text = _GROUPS.sub(groups, text)
    return text.replace("%", f" {percent} ")


def normalize_text(text: str, language: str = "pl", *, numbers: bool = False) -> str:
    """Tekst gotowy do porównania: małe litery, bez interpunkcji, pojedyncze spacje."""
    if language not in _ONES:
        raise ValidationError("bad_language", "Język musi być 'pl' albo 'en'.")
    text = unicodedata.normalize("NFC", text).lower().replace("\u00a0", " ")
    if numbers:
        text = _spell_numbers(text, language)
    return " ".join(normalize(text.replace("_", " ")))
