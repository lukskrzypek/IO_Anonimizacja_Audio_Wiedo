import tracemalloc
import wave

import numpy as np
import pytest

from audio import AudioSettings, process_audio
from audio.audio_io import decode_16k_mono

from .conftest import ScriptedTranscriber, make_wav, sentence


def whole_file_reference(path):
    """Dawny algorytm (cały plik w pamięci) jako wzorzec dla wersji blokowej."""
    with wave.open(str(path), "rb") as w:
        rate, channels = w.getframerate(), w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
    audio = data.astype(np.float32).reshape(-1, channels).T / 32768.0
    mono = audio.mean(axis=0) if channels > 1 else audio[0]
    if rate == 16000 or mono.size == 0:
        return mono
    n_out = round(mono.size * 16000 / rate)
    if mono.size == 1:
        return np.full(n_out, mono[0], dtype=np.float32)
    positions = np.minimum(np.arange(n_out, dtype=np.float64) * rate / 16000, mono.size - 1)
    return np.interp(positions, np.arange(mono.size, dtype=np.float64), mono).astype(np.float32)


def write_noise(path, frames, rate, channels):
    noise = np.random.default_rng(1).integers(-30000, 30000, frames * channels, dtype="<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(noise.tobytes())
    return path


@pytest.mark.parametrize("rate", [8000, 16000, 22050, 44100, 48000])
@pytest.mark.parametrize("channels", [1, 2])
def test_blocks_give_identical_samples(tmp_path, monkeypatch, rate, channels):
    monkeypatch.setattr("audio.audio_io._BLOCK_FRAMES", 100)
    for frames in (0, 1, 2, 99, 100, 101, 1234):
        path = write_noise(tmp_path / f"{frames}.wav", frames, rate, channels)
        result = decode_16k_mono(str(path))
        assert result.dtype == np.float32
        np.testing.assert_array_equal(result, whole_file_reference(path))


@pytest.mark.parametrize("rate", [16000, 44100])
def test_truncated_file_gives_shorter_result(tmp_path, monkeypatch, rate):
    monkeypatch.setattr("audio.audio_io._BLOCK_FRAMES", 100)
    path = write_noise(tmp_path / "cut.wav", 1000, rate, 1)
    path.write_bytes(path.read_bytes()[:-600])  # nagłówek nadal mówi o 1000 próbkach
    expected = 700 if rate == 16000 else round(700 * 16000 / rate)
    assert decode_16k_mono(str(path)).size == expected


def test_block_size_does_not_change_detections_or_output(tmp_path, monkeypatch):
    source = make_wav(tmp_path / "in.wav", 6.0, sr=44100, channels=2)
    results = []
    for block in (333, 10**7):
        monkeypatch.setattr("audio.audio_io._BLOCK_FRAMES", block)
        out = tmp_path / f"out{block}.wav"
        transcriber = ScriptedTranscriber(sentence("mój numer to 600 123 456", 500))
        config = {"scope": ["audio"], "language": "pl"}
        detections = process_audio(
            str(source), str(out), config, settings=AudioSettings(), transcriber=transcriber
        )
        results.append((detections, out.read_bytes()))
    assert results[0] == results[1] and len(results[0][0]) == 1


def test_decoding_does_not_copy_whole_file(tmp_path):
    path = write_noise(tmp_path / "long.wav", 30 * 48000, 48000, 2)
    tracemalloc.start()
    try:
        result = decode_16k_mono(str(path))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < result.nbytes + 8_000_000  # wynik plus bieżący blok
