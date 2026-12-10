import pytest

from audio import Word
from audio.pii import _pesel_valid, find_pii

from .conftest import sentence


def found(text, lang="pl"):
    words = sentence(text)
    return [(s.label, " ".join(w.text for w in words[s.first : s.last + 1]))
            for s in find_pii(words, lang)]  # fmt: skip


def labels(text, lang="pl"):
    return [lbl for lbl, _ in found(text, lang)]


def test_pl_example_from_task():
    assert found("Nazywam się Jan Kowalski, mój numer to 600 123 456") == [
        ("name", "Jan Kowalski,"),
        ("phone", "600 123 456"),
    ]


def test_en_example():
    assert found("My name is John Smith and my phone number is 555 123 4567", "en") == [
        ("name", "John Smith"),
        ("phone", "555 123 4567"),
    ]


@pytest.mark.parametrize(
    "text",
    ["mój numer 600123456", "zadzwoń pod +48 600 123 456", "numer 600-123-456",
     "sześć zero zero jeden dwa trzy cztery pięć sześć"],
)  # fmt: skip
def test_phone_pl(text):
    assert labels(text) == ["phone"]


def test_phone_en_spoken_digits():
    assert labels("call me on six zero zero one two three four five six", "en") == ["phone"]


def test_short_number_needs_context():
    assert labels("zadzwoń pod 123 4567") == ["phone"]
    assert labels("w pokoju 123 4567 osób") == []


@pytest.mark.parametrize("text", ["mój PESEL to 44051401359", "pesel 44 05 14 01 359"])
def test_pesel(text):
    assert labels(text) == ["pesel"]


def test_pesel_checksum():
    assert _pesel_valid("44051401359") and not _pesel_valid("44051401350")


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("mój adres to jan.kowalski@example.com", "pl"),
        ("pisz na jan kropka kowalski małpa example kropka com", "pl"),
        ("email me at john dot smith at example dot com", "en"),
    ],
)
def test_email(text, lang):
    assert labels(text, lang) == ["email"]


def test_email_spoken_span_excludes_preposition():
    ((_, span),) = found("email me at john dot smith at example dot com", "en")  # noqa: RUF059
    assert span == "john dot smith at example dot com"


def test_address_pl():
    assert found("Mieszkam na ulicy Długiej 5 mieszkanie 12") == [
        ("address", "ulicy Długiej 5 mieszkanie 12")
    ]
    assert labels("biuro przy ul. Marszałkowska 10/12") == ["address"]
    assert labels("kod pocztowy 00-950 Warszawa") == ["address"]


def test_address_en():
    assert found("I live at 221 Baker Street", "en") == [("address", "221 Baker Street")]


@pytest.mark.parametrize(
    "text",
    ["Jestem Anna Nowak", "Pani Nowak oddzwoni jutro", "Wczoraj Anna Nowak była w biurze"],
)
def test_names(text):
    assert labels(text) == ["name"]


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("Dzisiaj mamy ładną pogodę i 15 uczestników w 2024 roku", "pl"),
        ("Jestem bardzo zmęczony po całym dniu", "pl"),
        ("The meeting starts at 10 30 tomorrow", "en"),
        ("I am Happy to see you", "en"),
        ("we meet at five pm", "en"),
    ],
)
def test_no_false_positives(text, lang):
    assert labels(text, lang) == []


def test_long_pause_breaks_digit_run():
    words = [Word("600", 0, 300), Word("123", 5000, 5300), Word("456", 5400, 5700)]
    assert find_pii(words, "pl") == []


def test_overlap_prefers_longer_span():
    # "ulicy Jana Kowalskiego 5": adres ma wygrać z imieniem i nazwiskiem w środku
    assert found("ulicy Jana Kowalskiego 5") == [("address", "ulicy Jana Kowalskiego 5")]
