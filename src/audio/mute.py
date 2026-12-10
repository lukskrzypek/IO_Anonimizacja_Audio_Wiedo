"""Wyciszanie zakresów z miękkimi krawędziami (strumieniowo) i wycinanie oryginałów.

Zakresy `[start_ms, end_ms]` z `Detection` są wyciszane w całości (już zawierają margines).
Fade (domyślnie 20 ms) leży POZA zakresem: opada do zera tuż przed `start`, rośnie tuż po `end`,
więc ani próbka danych osobowych nie przechodzi w fade.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass

import numpy as np

from .audio_io import AudioInfo, AudioWriter, iter_frames, ms_to_sample, pcm16_wav_bytes


@dataclass(frozen=True)
class _Zone:
    s: int  # początek strefy ciszy (próbka)
    e: int  # koniec strefy ciszy (wyłącznie)
    fade: int

    @property
    def lo(self) -> int:
        return self.s - self.fade

    @property
    def hi(self) -> int:
        return self.e + self.fade


def _zones(ranges_ms: list[tuple[int, int]], sr: int, fade: int) -> list[_Zone]:
    spans = sorted(
        (max(0, ms_to_sample(s, sr)), ms_to_sample(e, sr)) for s, e in ranges_ms if e > s
    )
    merged: list[list[int]] = []
    for s, e in spans:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [_Zone(s, e, fade) for s, e in merged if e > s]


def _gain(t: np.ndarray, z: _Zone) -> np.ndarray:
    g = np.ones(t.shape, dtype=np.float32)
    g[(t >= z.s) & (t < z.e)] = 0.0
    if z.fade > 0:
        before = t < z.s
        after = t >= z.e
        g[before] = 0.5 * (1 + np.cos(np.pi * (t[before] - z.lo) / z.fade))
        g[after] = 0.5 * (1 - np.cos(np.pi * (t[after] - z.e) / z.fade))
    return g


def mute_file(
    input_path: str,
    output_path: str,
    info: AudioInfo,
    ranges_ms: list[tuple[int, int]],
    fade_ms: int,
) -> None:
    """Zapisuje kopię pliku z wyciszonymi zakresami. Bez zakresów: bajt-w-bajt kopia."""
    zones = _zones(ranges_ms, info.sample_rate, ms_to_sample(fade_ms, info.sample_rate))
    if not zones:
        shutil.copyfile(input_path, output_path)
        return
    pos, i = 0, 0
    with AudioWriter(output_path, info) as w:
        for block in iter_frames(input_path):
            a, b = pos, pos + block.shape[1]
            while i < len(zones) and zones[i].hi <= a:
                i += 1
            j = i
            if j < len(zones) and zones[j].lo < b:
                block = block.copy()
                while j < len(zones) and zones[j].lo < b:
                    z = zones[j]
                    lo, hi = max(a, z.lo), min(b, z.hi)
                    if hi > lo:
                        block[:, lo - a : hi - a] *= _gain(np.arange(lo, hi), z)
                    j += 1
            w.write(block)
            pos = b


def extract_segments(
    input_path: str, info: AudioInfo, ranges_ms: dict[str, tuple[int, int]]
) -> dict[str, bytes]:
    """Dla każdego id: kompletny WAV PCM16 z oryginalnymi próbkami z zakresu (ten sam
    przelicznik ms->próbka co przy wyciszaniu)."""
    sr = info.sample_rate
    want = {
        k: (max(0, ms_to_sample(s, sr)), ms_to_sample(e, sr)) for k, (s, e) in ranges_ms.items()
    }
    chunks: dict[str, list[np.ndarray]] = {k: [] for k in want}
    pos = 0
    for block in iter_frames(input_path):
        a, b = pos, pos + block.shape[1]
        for k, (s, e) in want.items():
            lo, hi = max(a, s), min(b, e)
            if hi > lo:
                chunks[k].append(block[:, lo - a : hi - a].copy())
        pos = b
    empty = np.zeros((info.channels, 0), dtype=np.float32)
    return {
        k: pcm16_wav_bytes(np.concatenate(v, axis=1) if v else empty, sr) for k, v in chunks.items()
    }
