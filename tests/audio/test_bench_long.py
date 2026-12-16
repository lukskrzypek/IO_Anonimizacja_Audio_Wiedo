import importlib.util
import tempfile
from pathlib import Path

import pytest

from .conftest import ScriptedTranscriber, make_wav

SCRIPT = Path(__file__).parents[2] / "scripts" / "bench_audio_long.py"


def load_script():
    spec = importlib.util.spec_from_file_location("bench_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_short_run_reports_rtf_and_cleans_up(tmp_path, capsys, monkeypatch):
    script = load_script()
    transcriber = ScriptedTranscriber([])  # ATRAPA
    monkeypatch.setattr(script, "_make_transcriber", lambda settings: transcriber)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(work))
    sample = make_wav(tmp_path / "s.wav", 1.0)
    assert script.main(["--input", str(sample), "--minutes", "0.1"]) == 0
    out = capsys.readouterr().out
    assert "audio=6.0s" in out and "rtf=" in out
    assert transcriber.last_audio_shape == (6 * 16000,)
    assert list(work.iterdir()) == []


@pytest.mark.parametrize("minutes", ["0", "-1", "31"])
def test_minutes_out_of_range(minutes):
    with pytest.raises(SystemExit) as error:
        load_script().main(["--minutes", minutes])
    assert error.value.code == 2


def test_missing_sample(tmp_path, capsys):
    assert load_script().main(["--input", str(tmp_path / "brak.wav"), "--minutes", "0.1"]) == 2
    err = capsys.readouterr().err
    assert "Błąd" in err and str(tmp_path) not in err


def test_different_formats_rejected(tmp_path):
    first = make_wav(tmp_path / "a.wav", 1.0)
    second = make_wav(tmp_path / "b.wav", 1.0, sr=8000)
    assert load_script().main(["--input", str(first), str(second), "--minutes", "0.1"]) == 2
