"""Typy z core, WAV/MP3 bez PyAV, ten sam plik, sprzątanie i voice_mode."""

import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from audio import Detection, JobConfig, ValidationError, process_audio, register
from audio.audio_io import ms_to_sample, probe
from core import registry
from core.errors import ValidationError as CoreValidationError
from core.types import Detection as CoreDetection

from .conftest import ScriptedTranscriber, make_wav, read_wav, sentence

TEXT = "Nazywam się Jan Kowalski, mój numer to 600 123 456"


def test_types_match_core():
    assert ValidationError is CoreValidationError
    assert Detection is CoreDetection
    made = Detection(
        id="det_a0001",
        type="speech_pii",
        start_ms=0,
        end_ms=10,
        bbox=None,
        track_id=None,
        confidence=0.5,
        label="name",
        status="auto",
    )
    assert Detection.from_dict(made.to_dict()) == made
    with pytest.raises(ValidationError) as exc:
        Detection(
            id="",
            type="speech_pii",
            start_ms=0,
            end_ms=10,
            bbox=None,
            track_id=None,
            confidence=0.5,
            label="name",
            status="auto",
        )
    assert exc.value.code == "detection_invalid"


def test_register_does_not_run_on_import():
    # Pytest zaimportował audio już podczas zbierania testów. Sprawdź pierwszy import.
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from core import registry\n"
            "import audio\n"
            "assert registry.get_audio() is registry.stub_process_audio\n",
        ],
        cwd=Path(__file__).resolve().parents[2] / "src",
        check=True,
        timeout=30,
    )
    assert registry.get_audio() is registry.stub_process_audio
    register()
    assert registry.get_audio() is process_audio


@pytest.mark.parametrize("channels", [1, 2])
@pytest.mark.parametrize("sample_rate", [16000, 48000])
def test_wav_channels_and_rate_survive_mute(tmp_path, cfg, settings, channels, sample_rate):
    source = make_wav(tmp_path / "in.wav", 4.0, sr=sample_rate, channels=channels)
    out = tmp_path / "out.wav"
    transcriber = ScriptedTranscriber(sentence(TEXT, 500))
    detections = process_audio(
        str(source), str(out), cfg, settings=settings, transcriber=transcriber
    )
    original, rate_in = read_wav(source)
    result, rate_out = read_wav(out)
    info = probe(str(out))
    assert rate_in == rate_out == sample_rate == info.sample_rate
    assert info.channels == channels and result.shape == original.shape
    assert transcriber.last_audio_shape == (4 * 16000,)
    span = detections[0]
    start = ms_to_sample(span.start_ms, sample_rate)
    end = ms_to_sample(span.end_ms, sample_rate)
    assert np.abs(result[start:end]).max() == 0
    assert np.abs(original[start:end]).max() > 0


def test_more_than_two_channels_rejected(tmp_path, cfg, settings):
    source = make_wav(tmp_path / "three.wav", 1.0, channels=3)
    out = tmp_path / "out.wav"
    with pytest.raises(ValidationError) as exc:
        process_audio(
            str(source),
            str(out),
            cfg,
            settings=settings,
            transcriber=ScriptedTranscriber(sentence(TEXT, 0)),
        )
    assert exc.value.code == "unsupported_channels"
    assert not out.exists()


def test_same_path_rejected(tmp_path, cfg, settings):
    source = make_wav(tmp_path / "in.wav", 1.0)
    before = source.read_bytes()
    nested = tmp_path / "nested"
    nested.mkdir()
    alias = nested / ".." / source.name
    transcriber = ScriptedTranscriber(sentence(TEXT, 0))
    for target in (source, alias):
        with pytest.raises(ValidationError) as exc:
            process_audio(str(source), str(target), cfg, settings=settings, transcriber=transcriber)
        assert exc.value.code == "same_input_output"
    assert source.read_bytes() == before
    assert transcriber.calls == 0


def test_transcriber_error_leaves_output_and_temp_files(tmp_path, cfg, settings):
    source = make_wav(tmp_path / "in.wav", 2.0)
    out = tmp_path / "out.wav"
    out.write_bytes(b"STARY")
    before = {path.name for path in tmp_path.iterdir()}

    class Boom:
        def transcribe(self, audio, language):
            raise RuntimeError("asr")

    with pytest.raises(RuntimeError, match="asr"):
        process_audio(str(source), str(out), cfg, settings=settings, transcriber=Boom())
    assert out.read_bytes() == b"STARY"
    assert {path.name for path in tmp_path.iterdir()} == before


def test_write_error_removes_temp_and_keeps_previous_output(tmp_path, cfg, settings, monkeypatch):
    source = make_wav(tmp_path / "in.wav", 4.0)
    out = tmp_path / "out.wav"
    out.write_bytes(b"STARY")
    before = {path.name for path in tmp_path.iterdir()}

    def fail_mute(*_args, **_kwargs):
        raise RuntimeError("zapis")

    monkeypatch.setattr("audio.pipeline.mute_file", fail_mute)
    with pytest.raises(RuntimeError, match="zapis"):
        process_audio(
            str(source),
            str(out),
            cfg,
            settings=settings,
            transcriber=ScriptedTranscriber(sentence(TEXT, 500)),
        )
    assert out.read_bytes() == b"STARY"
    assert {path.name for path in tmp_path.iterdir()} == before


def test_voice_modify_is_an_error_and_writes_nothing(tmp_path, cfg, settings):
    source = make_wav(tmp_path / "in.wav", 2.0)
    out = tmp_path / "out.wav"
    transcriber = ScriptedTranscriber(sentence(TEXT, 0))
    modify = JobConfig(scope=["audio"], voice_mode="modify", language="pl")
    with pytest.raises(ValidationError) as exc:
        process_audio(str(source), str(out), modify, settings=settings, transcriber=transcriber)
    assert exc.value.code == "voice_mode_unavailable"
    assert "tygodniu 5" in exc.value.message_pl
    assert not out.exists()
    assert transcriber.calls == 0

    face = JobConfig(scope=["face"], voice_mode="modify", language="pl")
    copied = tmp_path / "copy.wav"
    detections = process_audio(
        str(source), str(copied), face, settings=settings, transcriber=transcriber
    )
    assert detections == [] and transcriber.calls == 0
    assert copied.read_bytes() == source.read_bytes()


@pytest.mark.slow
def test_mp3_mute_roundtrip_via_ffmpeg(tmp_path, cfg, settings):
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("brak ffmpeg/ffprobe")
    from audio.audio_io import iter_frames
    from core.media import mux

    sample_rate = 44100
    wav = make_wav(tmp_path / "src.wav", 10.0, sr=sample_rate, channels=1)
    mp3 = tmp_path / "in.mp3"
    mux(None, wav, mp3, container="mp3")
    out = tmp_path / "out.mp3"
    before = {path.name for path in tmp_path.iterdir()}
    detections = process_audio(
        str(mp3),
        str(out),
        cfg,
        settings=settings,
        transcriber=ScriptedTranscriber(sentence(TEXT, 2000)),
    )
    info_in, info_out = probe(str(mp3)), probe(str(out))
    assert info_out.fmt == "mp3" and info_in.fmt == "mp3"
    assert info_out.sample_rate == sample_rate and info_out.channels == 1
    assert abs(info_out.duration_s - info_in.duration_s) < 0.15
    assert len(detections) == 2
    decoded = np.concatenate(list(iter_frames(str(out))), axis=1)
    span = detections[1]
    start = ms_to_sample(span.start_ms + 100, sample_rate)
    end = ms_to_sample(span.end_ms - 100, sample_rate)
    assert np.abs(decoded[:, start:end]).max() < 0.02
    assert np.abs(decoded[:, : sample_rate // 2]).max() > 0.2
    leftover = {path.name for path in tmp_path.iterdir()} - before
    assert leftover == {"out.mp3"}
