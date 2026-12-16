import importlib.util
import json
from pathlib import Path

import pytest

from audio import ValidationError, Word
from audio.text_normalize import normalize_text

from .conftest import make_wav

SCRIPT = Path(__file__).parents[2] / "scripts" / "eval_wer.py"


def load_script():
    spec = importlib.util.spec_from_file_location("eval_wer_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Zażółć, GĘŚLĄ jaźń!", "zażółć gęślą jaźń"),
        ("  Ala   ma\tkota...  ", "ala ma kota"),
        ("z\u0307ółć", "żółć"),
        ("Don’t stop_now", "don't stop now"),
        ("", ""),
        (" ?! ", ""),
    ],
)
def test_text(text, expected):
    assert normalize_text(text) == expected


@pytest.mark.parametrize(
    ("text", "language", "expected"),
    [
        ("15", "pl", "piętnaście"),
        ("221", "en", "two hundred twenty one"),
        ("0", "pl", "zero"),
        ("2 500 zł", "pl", "dwa tysiące pięćset zł"),
        ("12000", "pl", "dwanaście tysięcy"),
        ("1 000 000", "pl", "milion"),
        ("1,250,000", "en", "one million two hundred fifty thousand"),
        ("999999", "en", "nine hundred ninety nine thousand nine hundred ninety nine"),
        ("601 234 567", "pl", "sześć zero jeden dwa trzy cztery pięć sześć siedem"),
        ("601234567", "pl", "sześć zero jeden dwa trzy cztery pięć sześć siedem"),
        ("555-0147", "en", "five five five zero one four seven"),
        ("+48 600", "pl", "plus cztery osiem sześć zero zero"),
        ("007", "en", "zero zero seven"),
        ("32-600", "pl", "trzydzieści dwa sześćset"),
        ("10:30", "en", "ten thirty"),
        ("2019-2023", "en", "two thousand nineteen two thousand twenty three"),
        ("3,5%", "pl", "trzy przecinek pięć procent"),
        ("0.05", "en", "zero point zero five"),
        ("15a", "pl", "piętnaście a"),
        ("the 21st", "en", "the 21st"),
    ],
)
def test_numbers(text, language, expected):
    assert normalize_text(text, language, numbers=True) == expected


def test_numbers_are_optional():
    assert normalize_text("Mam 15 lat.") == "mam 15 lat"


def test_unknown_language():
    with pytest.raises(ValidationError) as error:
        normalize_text("abc", "de")
    assert error.value.code == "bad_language"


def test_cli_two_strings_with_numbers(capsys):
    args = ["Mam 2 koty.", "mam dwa koty", "--text", "--normalize-numbers", "--json"]
    assert load_script().main(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["normalized"]["wer"] == 0.0 and out["raw"]["substitutions"] == 3
    assert out["wer"] == 0.0


def test_cli_saves_json_and_accepts_bom(tmp_path):
    (tmp_path / "r.txt").write_text("ala ma kota", encoding="utf-8-sig")
    (tmp_path / "h.txt").write_text("ala ma", encoding="utf-8")
    out = tmp_path / "wynik" / "w.json"
    args = [str(tmp_path / "r.txt"), str(tmp_path / "h.txt"), "--out", str(out)]
    assert load_script().main(args) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["raw"]["deletions"] == 1
    assert list(out.parent.iterdir()) == [out]


@pytest.mark.parametrize("out_name", ["r.txt", "brak.txt"])
def test_cli_input_errors(tmp_path, capsys, out_name):
    ref = tmp_path / "r.txt"
    ref.write_text("ala", encoding="utf-8")
    hyp = ref if out_name == "r.txt" else tmp_path / out_name
    args = [str(ref), str(hyp), "--out", str(ref)]
    assert load_script().main(args) == 2
    assert ref.read_text(encoding="utf-8") == "ala"
    assert str(tmp_path) not in capsys.readouterr().err


@pytest.mark.parametrize("args", [["ala"], ["a", "b", "--wav", "x.wav"]])
def test_cli_argument_errors(args):
    with pytest.raises(SystemExit) as error:
        load_script().main(args)
    assert error.value.code == 2


class FakeTranscriber:  # ATRAPA
    def transcribe(self, audio, language):
        return [Word("secretword", 0, 500), Word("2", 600, 900)]


def test_cli_wav_reports_wer_and_rtf(tmp_path, capsys, monkeypatch):
    script = load_script()
    monkeypatch.setattr(script, "_make_transcriber", lambda model, model_dir: FakeTranscriber())
    wav = make_wav(tmp_path / "s.wav", 1.0)
    ann = tmp_path / "s.json"
    ann.write_text('{"reference_text": "secretword dwa", "language": "pl"}', encoding="utf-8")
    args = ["--wav", str(wav), "--annotation", str(ann), "--model", "base", "--normalize-numbers"]
    assert script.main([*args, "--json"]) == 0
    text = capsys.readouterr().out
    out = json.loads(text)
    assert out["normalized"]["wer"] == 0.0 and out["rtf"] >= 0 and out["model"] == "base"
    assert "secretword" not in text


def test_cli_wav_with_bad_annotation(tmp_path):
    ann = tmp_path / "s.json"
    ann.write_text("{}", encoding="utf-8")
    assert load_script().main(["--wav", "x.wav", "--annotation", str(ann)]) == 2
