"""Odczyt i zapis WAV (stdlib ``wave`` + numpy) oraz MP3 (FFmpeg przez ``core.media``).

Cały plik natywny nie jest trzymany w pamięci: zejście do 16 kHz mono (wejście Whisper) idzie
blokami, w pamięci jest tylko wynik i bieżący blok. Format wyjściowy jest taki jak wejściowy.
WAV zapisujemy jako PCM 16-bit
(wejście 8/24/32-bit jest kwantowane do 16 bitów). MP3 idzie przez tymczasowy WAV;
bitrate po zapisie jest domyślny dla ``libmp3lame`` (``core.media.mux`` nie przyjmuje bitrate).
"""

from __future__ import annotations

import os
import tempfile
import wave
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from core.errors import MediaError, ValidationError
from core.media import mux, split_streams
from core.validation import validate_media

MAX_DURATION_S = 30 * 60
SUPPORTED = {".wav": "wav", ".mp3": "mp3"}
_TARGET_RATE = 16000
_BLOCK_FRAMES = 65536

_UNSUPPORTED_FORMAT = "Nieobsługiwany format pliku audio. Dozwolone: WAV i MP3."
_CORRUPT = "Nie można odczytać pliku audio (uszkodzony lub brak ścieżki)."
_CHANNELS = "Plik audio ma więcej niż dwa kanały. Dozwolone są mono i stereo."
_TOO_LONG = "Materiał jest dłuższy niż 30 minut."
_SAME_PATH = "Plik wynikowy nie może być tym samym plikiem co plik wejściowy."
_MP3_WRITE = "Nie można zapisać pliku MP3."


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


def reject_same_path(input_path: str, output_path: str) -> None:
    """Ta sama ścieżka po ``resolve`` (w tym ``..`` i dowiązania) nie jest dozwolona."""
    if Path(input_path).resolve() == Path(output_path).resolve():
        raise ValidationError("same_input_output", _SAME_PATH)


@contextmanager
def atomic_output(output_path: str) -> Iterator[str]:
    """Zapis do pliku tymczasowego obok celu i ``os.replace`` na końcu.

    Wyjątek (także ``KeyboardInterrupt``) usuwa plik tymczasowy i nie zostawia
    niedokończonego pliku wynikowego.
    """
    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, tmp_name = tempfile.mkstemp(
        prefix="anon-",
        suffix=destination.suffix or ".part",
        dir=destination.parent,
    )
    os.close(descriptor)
    tmp = Path(tmp_name)
    try:
        yield tmp_name
        os.replace(tmp, destination)
    finally:
        if tmp.exists():
            tmp.unlink()


def copy_atomic(source: str, output_path: str) -> None:
    """Kopia bajt w bajt przez plik tymczasowy."""
    with atomic_output(output_path) as tmp:
        _copy_file(source, tmp)


def probe(path: str) -> AudioInfo:
    with open_as_wav(path) as (_wav_path, info):
        return info


def iter_frames(path: str) -> Iterator[np.ndarray]:
    """Kolejne bloki float32 o kształcie (kanały, próbki), w natywnej częstotliwości."""
    with open_as_wav(path) as (wav_path, _info):
        yield from _iter_wav_blocks(wav_path)


def decode_16k_mono(path: str) -> np.ndarray:
    """Cały plik jako float32 mono 16 kHz (wejście dla Whisper)."""
    with open_as_wav(path) as (wav_path, info):
        with wave.open(wav_path, "rb") as handle:
            frames = handle.getnframes()
        return _to_16k_mono(_iter_wav_blocks(wav_path), frames, info.sample_rate)


@contextmanager
def open_as_wav(path: str) -> Iterator[tuple[str, AudioInfo]]:
    """Ścieżka WAV do odczytu oraz ``AudioInfo`` formatu źródłowego (wav albo mp3).

    MP3 jest dekodowane raz, do tymczasowego WAV PCM16 (``core.media.split_streams``).
    Katalog tymczasowy znika przy wyjściu z kontekstu.
    """
    fmt = _fmt_of(path)
    if not Path(path).is_file():
        raise FileNotFoundError(path)
    if fmt == "wav":
        yield path, _wav_info(path, "wav")
        return
    with tempfile.TemporaryDirectory(prefix="anon-audio-") as folder:
        wav_path = _mp3_to_wav(path, Path(folder))
        yield str(wav_path), _wav_info(str(wav_path), "mp3")


def wav_to_mp3(wav_path: Path, output_path: Path) -> None:
    """Koduje WAV do MP3 przez ``core.media.mux`` (domyślny bitrate ``libmp3lame``)."""
    try:
        mux(None, wav_path, output_path, container="mp3")
    except MediaError as exc:
        raise ValidationError("corrupt_audio", _MP3_WRITE) from exc


class AudioWriter:
    """Zapis strumieniowy WAV PCM16. Bloki float32 o kształcie (kanały, próbki)."""

    def __init__(self, path: str, info: AudioInfo) -> None:
        if info.fmt != "wav":
            raise ValidationError("unsupported_format", _UNSUPPORTED_FORMAT)
        if info.channels not in (1, 2):
            raise ValidationError("unsupported_channels", _CHANNELS)
        self.info = info
        self._wav = wave.open(path, "wb")
        self._wav.setnchannels(info.channels)
        self._wav.setsampwidth(2)
        self._wav.setframerate(info.sample_rate)

    def write(self, block: np.ndarray) -> None:
        self._wav.writeframes(_to_pcm16(block))

    def close(self) -> None:
        self._wav.close()

    def __enter__(self) -> AudioWriter:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> None:
        self.close()


def pcm16_wav_bytes(samples: np.ndarray, sample_rate: int) -> bytes:
    """Kompletny plik WAV PCM16 z tablicy (kanały, próbki)."""
    import io

    buf = io.BytesIO()
    with wave.open(buf, "wb") as handle:
        handle.setnchannels(samples.shape[0])
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(_to_pcm16(samples))
    return buf.getvalue()


def _fmt_of(path: str) -> str:
    fmt = SUPPORTED.get(Path(path).suffix.lower())
    if fmt is None:
        raise ValidationError("unsupported_format", _UNSUPPORTED_FORMAT)
    return fmt


def _wav_info(path: str, fmt: str) -> AudioInfo:
    if not Path(path).is_file():
        raise FileNotFoundError(path)
    try:
        with wave.open(path, "rb") as handle:
            channels = handle.getnchannels()
            rate = handle.getframerate()
            frames = handle.getnframes()
            width = handle.getsampwidth()
    except FileNotFoundError:
        raise
    except (wave.Error, EOFError):
        raise ValidationError("corrupt_audio", _CORRUPT) from None
    if channels > 2:
        raise ValidationError("unsupported_channels", _CHANNELS)
    if channels < 1 or rate <= 0 or width not in (1, 2, 3, 4):
        raise ValidationError("corrupt_audio", _CORRUPT)
    duration_s = frames / float(rate)
    if duration_s > MAX_DURATION_S:
        raise ValidationError("too_long", _TOO_LONG)
    return AudioInfo(fmt, rate, channels, duration_s, None)


def _iter_wav_blocks(path: str) -> Iterator[np.ndarray]:
    try:
        handle = wave.open(path, "rb")
    except FileNotFoundError:
        raise
    except (wave.Error, EOFError):
        raise ValidationError("corrupt_audio", _CORRUPT) from None
    with handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        if channels > 2:
            raise ValidationError("unsupported_channels", _CHANNELS)
        if channels < 1 or width not in (1, 2, 3, 4):
            raise ValidationError("corrupt_audio", _CORRUPT)
        while True:
            raw = handle.readframes(_BLOCK_FRAMES)
            if not raw:
                break
            yield _pcm_to_float(raw, channels, width)


def _pcm_to_float(raw: bytes, channels: int, width: int) -> np.ndarray:
    if width == 1:
        data = np.frombuffer(raw, dtype=np.uint8).astype(np.float32)
        data = (data - 128.0) / 128.0
    elif width == 2:
        data = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 3:
        data = _pcm24_to_float(raw)
    else:
        data = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    frames = data.size // channels
    return np.ascontiguousarray(data[: frames * channels].reshape(frames, channels).T)


def _pcm24_to_float(raw: bytes) -> np.ndarray:
    usable = len(raw) - (len(raw) % 3)
    raw = raw[:usable]
    packed = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
    values = packed[:, 0] | (packed[:, 1] << 8) | (packed[:, 2] << 16)
    values = np.where(values >= 0x800000, values - 0x1000000, values)
    return values.astype(np.float32) / 8388608.0


def _to_16k_mono(blocks: Iterator[np.ndarray], frames: int, sample_rate: int) -> np.ndarray:
    """Miksuje do mono i interpoluje liniowo do 16 kHz, blok po bloku.

    Próbka wyjściowa n leży w pozycji n * sample_rate / 16000 wejścia. Pozycje są liczone
    w indeksach całego nagrania, więc wynik nie zależy od podziału na bloki. `frames` to
    długość z nagłówka (rozmiar bufora); plik ucięty daje krótszy wynik.
    """
    resample = sample_rate != _TARGET_RATE
    capacity = int(round(frames * _TARGET_RATE / sample_rate)) if resample else frames
    out = np.zeros(capacity, dtype=np.float32)
    seen = done = 0  # przeczytane próbki wejścia, zapisane próbki wyjścia
    tail = np.zeros(0, dtype=np.float32)  # ostatnia próbka poprzedniego bloku
    for block in blocks:
        mono = block.mean(axis=0) if block.shape[0] > 1 else block[0]
        if not resample:
            out[seen : seen + mono.size] = mono
            seen += mono.size
            continue
        window = np.concatenate((tail, mono))
        first = seen - tail.size
        seen += mono.size
        # tylko pozycje przed ostatnią próbką okna: obaj sąsiedzi są już znani
        ready = min(capacity, ((seen - 1) * _TARGET_RATE - 1) // sample_rate + 1)
        if ready > done:
            out[done:ready] = _interpolate(window, first, done, ready, sample_rate)
            done = ready
        tail = window[-1:]
    if not resample:
        return out[:seen]
    total = int(round(seen * _TARGET_RATE / sample_rate))
    if total > done and tail.size:
        out[done:total] = _interpolate(tail, seen - 1, done, total, sample_rate)
    return out[:total]


def _interpolate(
    window: np.ndarray, first: int, start: int, stop: int, sample_rate: int
) -> np.ndarray:
    """Próbki wyjściowe [start, stop) z okna zaczynającego się od próbki wejścia `first`."""
    positions = (np.arange(start, stop, dtype=np.float64) * sample_rate) / _TARGET_RATE
    known = np.arange(first, first + window.size, dtype=np.float64)
    # poza ostatnią próbką np.interp powtarza jej wartość
    return np.interp(positions, known, window).astype(np.float32)


def _mp3_to_wav(path: str, workdir: Path) -> Path:
    try:
        media = validate_media(path)
    except ValidationError as exc:
        if exc.code == "duration_too_long":
            raise ValidationError("too_long", _TOO_LONG) from exc
        if exc.code in {"file_not_found", "ffprobe_missing"}:
            raise
        raise ValidationError("corrupt_audio", _CORRUPT) from exc
    try:
        _video, audio = split_streams(media, workdir)
    except MediaError as exc:
        raise ValidationError("corrupt_audio", _CORRUPT) from exc
    if audio is None or not audio.is_file():
        raise ValidationError("corrupt_audio", _CORRUPT)
    return audio


def _to_pcm16(block: np.ndarray) -> bytes:
    pcm = np.clip(np.asarray(block, dtype=np.float32).T, -1.0, 1.0)
    return (pcm * 32767.0).round().astype("<i2").tobytes()


def _copy_file(source: str, destination: str) -> None:
    import shutil

    shutil.copyfile(source, destination)
