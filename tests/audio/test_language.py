import numpy as np
import pytest

from audio import AudioSettings, FasterWhisperTranscriber, JobConfig, ValidationError, process_audio
from audio.asr import check_language

from .conftest import ScriptedTranscriber, make_wav


class FakeModel:  # ATRAPA
    def __init__(self):
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        return iter(()), None


def transcriber_with_fake_model(monkeypatch):
    transcriber = FasterWhisperTranscriber(AudioSettings())
    model = FakeModel()
    monkeypatch.setattr(transcriber, "_load", lambda: model)
    return transcriber, model


@pytest.mark.parametrize("language", ["pl", "en"])
def test_job_language_reaches_model_call(tmp_path, monkeypatch, language):
    transcriber, model = transcriber_with_fake_model(monkeypatch)
    wav = make_wav(tmp_path / "in.wav", 1.0)
    config = JobConfig(scope=["audio"], language=language)
    process_audio(str(wav), str(tmp_path / "out.wav"), config, transcriber=transcriber)
    assert [call["language"] for call in model.calls] == [language]


@pytest.mark.parametrize(
    ("extra", "code"),
    [
        ({}, "language_missing"),
        ({"language": None}, "language_missing"),
        ({"language": ""}, "language_missing"),
        ({"language": "de"}, "bad_language"),
        ({"language": "auto"}, "bad_language"),
        ({"language": "PL"}, "bad_language"),
        ({"language": ["pl"]}, "bad_language"),
    ],
)
def test_bad_config_language_stops_before_asr(tmp_path, extra, code):
    wav = make_wav(tmp_path / "in.wav", 1.0)
    out = tmp_path / "out.wav"
    transcriber = ScriptedTranscriber([])
    with pytest.raises(ValidationError) as error:
        process_audio(str(wav), str(out), {"scope": ["audio"], **extra}, transcriber=transcriber)
    assert error.value.code == code and "'pl' albo 'en'" in error.value.message_pl
    assert transcriber.calls == 0 and not out.exists()


@pytest.mark.parametrize("language", [None, "auto", "de"])
def test_transcriber_never_autodetects(monkeypatch, language):
    transcriber, model = transcriber_with_fake_model(monkeypatch)
    with pytest.raises(ValidationError):
        transcriber.transcribe(np.zeros(16000, dtype=np.float32), language)
    assert model.calls == []


def test_check_language_returns_value():
    assert check_language("en") == "en"
