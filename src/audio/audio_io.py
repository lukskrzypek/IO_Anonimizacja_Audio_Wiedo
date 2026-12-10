"""Odczyt/zapis WAV i MP3 (PyAV – zależność faster-whisper), strumieniowo.

Całe nagranie nigdy nie jest trzymane w pamięci w natywnej rozdzielczości (30 min stereo 48 kHz
to ~700 MB float32); tylko wersja 16 kHz mono dla ASR (~115 MB / 30 min).
Format wyjściowy = format wejściowy. WAV zapisujemy jako PCM 16-bit (WAV 24-bit/float
wejściowy zostanie zapisany jako 16-bit – do omówienia, jeśli klient to wymaga).
"""

from __future__ import annotations

import io
import wave
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ._contracts import ValidationError

MAX_DURATION_S = 30 * 60
SUPPORTED = {".wav": "wav", ".mp3": "mp3"}


@dataclass(frozen=True)
class AudioInfo:
    fmt: str  # "wav" | "mp3"
    sample_rate: int
    channels: int
    duration_s: float
    bit_rate: int | None


def ms_to_sample(ms: float, sample_rate: int) -> int:
    """Jedyna konwersja ms -> próbka (wyciszanie i wycinanie oryginału muszą się zgadzać)."""
    return int(round(ms * sample_rate / 1000.0))


def _fmt_of(path: str) -> str:
    fmt = SUPPORTED.get(Path(path).suffix.lower())
    if fmt is None:
        raise ValidationError(
            "unsupported_format", "Nieobsługiwany format pliku audio. Dozwolone: WAV i MP3."
        )
    return fmt


def probe(path: str) -> AudioInfo:
    import av

    fmt = _fmt_of(path)
    if not Path(path).is_file():
        raise FileNotFoundError(path)
    try:
        with av.open(path) as c:
            st = c.streams.audio[0]
            dur = float(c.duration / 1_000_000) if c.duration else 0.0
            if not dur:  # brak nagłówka długości: policz po dekodowaniu
                dur = sum(f.samples for f in c.decode(st)) / st.rate
            info = AudioInfo(fmt, st.rate, st.channels, dur, st.bit_rate or None)
    except (av.error.FFmpegError, IndexError):
        raise ValidationError(
            "corrupt_audio", "Nie można odczytać pliku audio (uszkodzony lub brak ścieżki)."
        ) from None
    if info.duration_s > MAX_DURATION_S:
        raise ValidationError("too_long", "Materiał jest dłuższy niż 30 minut.")
    return info


def iter_frames(path: str) -> Iterator[np.ndarray]:
    """Kolejne bloki float32 o kształcie (kanały, próbki), w natywnej częstotliwości."""
    import av

    with av.open(path) as c:
        st = c.streams.audio[0]
        rs = av.AudioResampler(format="fltp", layout=st.layout.name, rate=st.rate)
        for frame in c.decode(st):
            for f in rs.resample(frame):
                yield f.to_ndarray()
        for f in rs.resample(None) or []:
            yield f.to_ndarray()


def decode_16k_mono(path: str) -> np.ndarray:
    """Cały plik jako float32 mono 16 kHz (wejście dla Whisper)."""
    import av

    chunks: list[np.ndarray] = []
    with av.open(path) as c:
        st = c.streams.audio[0]
        rs = av.AudioResampler(format="flt", layout="mono", rate=16000)
        for frame in c.decode(st):
            for f in rs.resample(frame):
                chunks.append(f.to_ndarray().reshape(-1))
        for f in rs.resample(None) or []:
            chunks.append(f.to_ndarray().reshape(-1))
    return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


class AudioWriter:
    """Zapis strumieniowy WAV (PCM16) lub MP3 – bloki (kanały, próbki) float32."""

    def __init__(self, path: str, info: AudioInfo) -> None:
        self.info = info
        self._path = path
        self._wav = None
        self._av = None
        if info.fmt == "wav":
            self._wav = wave.open(path, "wb")
            self._wav.setnchannels(info.channels)
            self._wav.setsampwidth(2)
            self._wav.setframerate(info.sample_rate)
        else:
            import av

            self._av = av.open(path, "w", format="mp3")
            st = self._av.add_stream("libmp3lame", rate=info.sample_rate)
            st.layout = "mono" if info.channels == 1 else "stereo"
            st.bit_rate = info.bit_rate or 128_000
            self._stream = st

    def write(self, block: np.ndarray) -> None:
        if self._wav is not None:
            self._wav.writeframes(_to_pcm16(block))
            return
        import av

        layout = "mono" if block.shape[0] == 1 else "stereo"
        frame = av.AudioFrame.from_ndarray(
            np.ascontiguousarray(block, dtype=np.float32), format="fltp", layout=layout
        )
        frame.sample_rate = self.info.sample_rate
        for pkt in self._stream.encode(frame):
            self._av.mux(pkt)

    def close(self) -> None:
        if self._wav is not None:
            self._wav.close()
        elif self._av is not None:
            for pkt in self._stream.encode(None):
                self._av.mux(pkt)
            self._av.close()

    def __enter__(self) -> AudioWriter:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


def _to_pcm16(block: np.ndarray) -> bytes:
    pcm = np.clip(block.T, -1.0, 1.0)  # (próbki, kanały) -> interleaved
    return (pcm * 32767.0).round().astype("<i2").tobytes()


def pcm16_wav_bytes(samples: np.ndarray, sample_rate: int) -> bytes:
    """Kompletny plik WAV PCM16 z tablicy (kanały, próbki)."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(samples.shape[0])
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(_to_pcm16(samples))
    return buf.getvalue()
