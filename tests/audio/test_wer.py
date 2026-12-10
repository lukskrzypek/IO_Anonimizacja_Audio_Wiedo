import json
import subprocess
import sys
from pathlib import Path

import pytest

from audio.wer import wer

SCRIPT = Path(__file__).parents[2] / "scripts" / "eval_wer.py"


def test_wer_basic():
    r = wer("ala ma kota", "ala ma psa")
    assert (r.substitutions, r.deletions, r.insertions) == (1, 0, 0)
    assert r.wer == pytest.approx(1 / 3)
    assert wer("ala ma kota", "ala kota").deletions == 1
    assert wer("ala kota", "ala ma kota").insertions == 1
    assert wer("a b c", "a b c").wer == 0.0


def test_normalization_and_diacritics():
    assert wer("Zażółć gęślą jaźń!", "zażółć GĘŚLĄ jaźń").wer == 0.0
    assert wer("Don't stop, believing.", "dont stop believing").substitutions == 1


def test_empty_reference():
    assert wer("", "").wer is None
    assert wer("", "cos tam").insertions == 2


def test_cli_text_and_json():
    p = subprocess.run(
        [sys.executable, str(SCRIPT), "ala ma kota", "ala ma psa", "--text", "--json"],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    out = json.loads(p.stdout)
    assert out["wer"] == pytest.approx(1 / 3) and out["substitutions"] == 1


def test_cli_files_and_threshold(tmp_path):
    (tmp_path / "r.txt").write_text("raz dwa trzy cztery", encoding="utf-8")
    (tmp_path / "h.txt").write_text("raz dwa", encoding="utf-8")
    p = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path / "r.txt"), str(tmp_path / "h.txt"),
         "--max-wer", "0.3"],
        capture_output=True, text=True,
    )  # fmt: skip
    assert "WER: 50.00%" in p.stdout and p.returncode == 1
