import wave
from pathlib import Path

import numpy as np
import pytest

from audio import AudioSettings, Detection, JobConfig, Word


def make_wav(path: Path, seconds: float, sr: int = 16000, channels: int = 1, amp: float = 0.5):
    """Sinus 440 Hz (stereo: drugi kanał 660 Hz) jako WAV PCM16."""
    t = np.arange(int(seconds * sr)) / sr
    chans = [amp * np.sin(2 * np.pi * (440 + 220 * c) * t) for c in range(channels)]
    pcm = (np.stack(chans, axis=1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path


def read_wav(path_or_bytes) -> tuple[np.ndarray, int]:
    """Zwraca (próbki int16 [n, kanały], sample_rate)."""
    import io

    src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, bytes) else str(path_or_bytes)
    with wave.open(src, "rb") as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        return data.reshape(-1, w.getnchannels()), w.getframerate()


def sentence(text: str, start_ms: int = 1000, per_word_ms: int = 350, gap_ms: int = 50,
             prob: float = 0.9) -> list[Word]:  # fmt: skip
    """Słowa ASR o równych czasach (do testów reguł bez prawdziwego ASR)."""
    out, t = [], start_ms
    for tok in text.split():
        out.append(Word(tok, t, t + per_word_ms, prob))
        t += per_word_ms + gap_ms
    return out


class ScriptedTranscriber:
    """Atrapa ASR zwracająca z góry ustalone słowa (bez modelu, bez sieci)."""

    def __init__(self, words: list[Word]):
        self.words = words
        self.calls = 0
        self.last_audio_shape = None

    def transcribe(self, audio, language):
        self.calls += 1
        self.last_audio_shape = audio.shape
        self.language = language
        return self.words


def make_detection(
    det_id: str,
    det_type: str,
    start_ms: int,
    end_ms: int,
    *,
    label: str | None = None,
    status: str = "auto",
    bbox: tuple[float, float, float, float] | None = None,
) -> Detection:
    """`Detection` z `core` nie ma wartości domyślnych."""
    return Detection(
        id=det_id,
        type=det_type,
        start_ms=start_ms,
        end_ms=end_ms,
        bbox=bbox,
        track_id=None,
        confidence=1.0,
        label=label,
        status=status,
    )


@pytest.fixture
def cfg():
    return JobConfig(scope=["audio"], language="pl")


@pytest.fixture
def settings():
    return AudioSettings(profile="dev")
