import json
from pathlib import Path

import pytest

from audio import Word
from audio.pii import Span, _is_first_name, _merge, find_pii
from audio.pipeline import _detections_from_words

from .conftest import sentence

ALLOWED = {"name", "phone", "email", "pesel", "address"}
DATA = Path(__file__).with_name("data")


def found(text, lang="pl"):
    words = sentence(text)
    return [
        (s.label, " ".join(w.text for w in words[s.first : s.last + 1]).strip(".,"))
        for s in find_pii(words, lang)
    ]


@pytest.mark.parametrize(
    ("text", "lang", "label", "expected"),
    [
        ("numer sześćset sto dwadzieścia trzy czterysta pięćdziesiąt sześć", "pl", "phone",
         "sześćset sto dwadzieścia trzy czterysta pięćdziesiąt sześć"),
        ("proszę dzwonić +48 600123456.", "pl", "phone", "+48 600123456"),
        ("it is six double oh one two three four five six", "en", "phone",
         "six double oh one two three four five six"),
        ("ring oh seven seven double zero nine one two three four", "en", "phone",
         "oh seven seven double zero nine one two three four"),
        (("pesel osiemdziesiąt pięć zero trzy dwanaście czterdzieści pięć sześćdziesiąt siedem "
          "osiem"), "pl", "pesel",
         "osiemdziesiąt pięć zero trzy dwanaście czterdzieści pięć sześćdziesiąt siedem osiem"),
        ("jej dane to 44051401350", "pl", "pesel", "44051401350"),
        ("pesel 4405140135", "pl", "pesel", "4405140135"),
        ("pisz na anna podkreślnik nowak małpa example kropka pl", "pl", "email",
         "anna podkreślnik nowak małpa example kropka pl"),
        ("write to jane.doe@example.org", "en", "email", "jane.doe@example.org"),
        ("mieszkam na ulicy Długiej piętnaście mieszkanie trzy", "pl", "address",
         "ulicy Długiej piętnaście mieszkanie trzy"),
        ("kod pocztowy trzydzieści dwa, sześćset", "pl", "address", "trzydzieści dwa, sześćset"),
        ("to będzie 32-600 Oświęcim", "pl", "address", "32-600 Oświęcim"),
        ("I live at fifteen Baker Street", "en", "address", "fifteen Baker Street"),
        ("the postcode is SW1A 1AA", "en", "address", "SW1A 1AA"),
        ("rozmawiałem z panem Zielińskim", "pl", "name", "Zielińskim"),
        ("zapytaj Tomasza Kamińskiego o to", "pl", "name", "Tomasza Kamińskiego"),
        ("Marek Wójcik z tej strony", "pl", "name", "Marek Wójcik"),
        ("this is David Miller speaking", "en", "name", "David Miller"),
    ],
)  # fmt: skip
def test_detects(text, lang, label, expected):
    assert found(text, lang) == [(label, expected)]


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        # phone / pesel
        ("raz dwa trzy sprawdzam mikrofon", "pl"),
        ("kwota to 1 250 000 000 złotych", "pl"),
        ("budżet to dwa miliony trzysta tysięcy złotych", "pl"),
        ("the population is 1,250,000 residents", "en"),
        # email
        ("look at example dot com for more", "en"),
        ("spotkajmy się at noon", "pl"),
        # address
        ("na placu stało pięć osób", "pl"),
        ("na ulicy było spokojnie", "pl"),
        ("we walked down the High Street", "en"),
        ("czekaliśmy trzydzieści dwa sześćset razy", "pl"),
        # name
        ("this is New York", "en"),
        ("pan premier zapowiedział przepisy", "pl"),
        ("jestem z Krakowa", "pl"),
        ("May I ask you something", "en"),
    ],
)
def test_ignores(text, lang):
    assert found(text, lang) == []


@pytest.mark.parametrize(("token", "expected"), [("Janowi", True), ("Annę", True), ("Dom", False)])
def test_first_name_inflection(token, expected):
    assert _is_first_name(token) is expected


def test_empty_input():
    assert find_pii([], "pl") == []


def test_merge_joins_overlapping_spans():
    merged = _merge([Span(3, 5, "address", 0.7), Span(0, 3, "name", 0.9), Span(7, 7, "phone", 1)])
    assert merged == [Span(0, 5, "name", 0.9), Span(7, 7, "phone", 1)]


def test_merge_keeps_adjacent_spans_separate():
    spans = [Span(0, 1, "name", 0.9), Span(2, 3, "phone", 0.9)]
    assert _merge(spans) == spans


def test_detection_covers_first_to_last_word_with_margin():
    words = sentence("numer to 600 123 456 dziękuję")
    (det,) = _detections_from_words(words, "pl", 150, 60_000)
    assert (det.start_ms, det.end_ms) == (words[2].start_ms - 150, words[4].end_ms + 150)


def test_margin_is_clipped_to_recording():
    words = [Word("600123456", 50, 900)]
    (det,) = _detections_from_words(words, "pl", 150, 1000)
    assert (det.start_ms, det.end_ms) == (0, 1000)


def _load(lang):
    path = DATA / f"pii_sentences_{lang}.json"
    return json.loads(path.read_text(encoding="utf-8"))["sentences"]


@pytest.mark.parametrize("lang", ["pl", "en"])
def test_dataset_shape(lang):
    items = _load(lang)
    for split in ("dev", "test"):
        part = [i for i in items if i["split"] == split]
        assert len(part) == 60
        assert sum(bool(i["pii"]) for i in part) == 30
    for item in items:
        assert " ".join(w["text"] for w in item["words"]) == " ".join(item["text"].split())
        assert all(g["label"] in ALLOWED for g in item["pii"])


@pytest.mark.parametrize("lang", ["pl", "en"])
def test_only_allowed_labels(lang):
    for item in _load(lang):
        spans = find_pii([Word(**w) for w in item["words"]], lang)
        assert {s.label for s in spans} <= ALLOWED


@pytest.mark.parametrize("lang", ["pl", "en"])
def test_dev_split_has_no_regression(lang):
    # tylko `dev`: zbiór `test` służy do raportu, nie do strojenia reguł
    for item in (i for i in _load(lang) if i["split"] == "dev"):
        spans = find_pii([Word(**w) for w in item["words"]], lang)
        covered = {n for s in spans for n in range(s.first, s.last + 1)}
        gold = {n for g in item["pii"] for n in range(g["first"], g["last"] + 1)}
        assert gold <= covered, item["id"]
        assert item["pii"] or not spans, item["id"]


@pytest.mark.parametrize("section", ["PL", "EN"])
def test_name_dictionary_size(section):
    text = (Path(find_pii.__code__.co_filename).with_name("data") / "first_names.txt").read_text(
        encoding="utf-8"
    )
    names = text.split(f"# {section}\n")[1].split("#")[0].split()
    assert len(set(names)) >= 300
