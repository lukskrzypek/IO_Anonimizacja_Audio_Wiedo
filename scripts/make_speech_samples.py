#!/usr/bin/env python3
"""Generuje syntetyczne nagrania mowy (TTS) z wymyślonymi danymi osobowymi i adnotacje czasowe.

    python scripts/make_speech_samples.py            # PL i EN
    python scripts/make_speech_samples.py --lang pl

Działanie (Windows, PowerShell 5.1, System.Speech, głosy Microsoft Paulina pl-PL i Zira en-US):
  1. każde zdanie jest syntetyzowane osobno do WAV (16 kHz, 16 bit, mono),
  2. zdania są sklejane z ciszą 0,5 s między nimi (`data/samples/speech_<lang>.wav`),
  3. czasy początku i końca każdego zdania wynikają z liczby próbek wygenerowanych plików,
     więc są dokładne co do próbki; zapis: `data/samples/annotations/speech_<lang>.json`.

To nagrania SYNTETYCZNE: wynik pomiarów na nich NIE jest reprezentatywny dla FR-07
(nie ma szumu, akcentów, nakładania się głosów). Wszystkie dane osobowe są zmyślone.
Pliki WAV nie trafiają do repo (`data/samples/*` jest w .gitignore); adnotacje tak.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "data" / "samples"
ANNOTATIONS = SAMPLES / "annotations"
SAMPLE_RATE = 16000
GAP_MS = 500
SCHEMA_VERSION = 1


@dataclass(frozen=True)
class Pii:
    """Zmyślona dana osobowa w zdaniu.

    `keys`: znormalizowane (małe litery) słowa, które muszą się znaleźć w wykrytym zakresie
    (imiona, ulice). `digits`: ciąg cyfr (telefon, PESEL), porównywany po złożeniu cyfr.
    """

    label: str
    text: str
    keys: tuple[str, ...] = ()
    digits: str = ""


@dataclass(frozen=True)
class Sentence:
    text: str  # dokładnie to, co mówi TTS (tekst referencyjny do WER)
    pii: tuple[Pii, ...] = field(default_factory=tuple)


LANGS: dict[str, dict[str, Any]] = {
    "pl": {
        "culture": "pl-PL",
        "voice": "Microsoft Paulina Desktop",
        "sentences": [
            Sentence("Dzień dobry państwu."),
            Sentence(
                "Nazywam się Jan Kowalski i jestem reporterem.",
                (Pii("name", "Jan Kowalski", keys=("jan", "kowalski")),),
            ),
            Sentence(
                "Proszę dzwonić na numer sześć zero jeden dwa trzy cztery pięć sześć siedem.",
                (Pii("phone", "601 234 567", digits="601234567"),),
            ),
            Sentence(
                "Mieszkam przy ulicy Kwiatowej 15 w Krakowie.",
                (Pii("address", "ulicy Kwiatowej 15", keys=("kwiatowej", "15")),),
            ),
            Sentence(
                "Mój adres e-mail to anna kropka nowak małpa example kropka com.",
                (Pii("email", "anna.nowak@example.com", keys=("anna", "nowak", "example")),),
            ),
            Sentence(
                "Pan Piotr Wiśniewski złożył wniosek w urzędzie miasta.",
                (Pii("name", "Piotr Wiśniewski", keys=("piotr", "wiśniewski")),),
            ),
            Sentence("Jutro będzie słonecznie."),
        ],
    },
    "en": {
        "culture": "en-US",
        "voice": "Microsoft Zira Desktop",
        "sentences": [
            Sentence("Good evening everyone."),
            Sentence(
                "My name is John Smith and I am a reporter.",
                (Pii("name", "John Smith", keys=("john", "smith")),),
            ),
            Sentence(
                "Please call me on two zero two five five five zero one four seven.",
                (Pii("phone", "202 555 0147", digits="2025550147"),),
            ),
            Sentence(
                "I live at 221 Baker Street in London.",
                (Pii("address", "221 Baker Street", keys=("221", "baker")),),
            ),
            Sentence(
                "You can write to me at sarah dot miller at example dot com.",
                (Pii("email", "sarah.miller@example.com", keys=("sarah", "miller", "example")),),
            ),
            Sentence(
                "Doctor Emily Brown filed the request at the city office.",
                (Pii("name", "Emily Brown", keys=("emily", "brown")),),
            ),
            Sentence("It will be sunny tomorrow."),
        ],
    },
}

_PS_SCRIPT = r"""
param([string]$JobFile)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$job = Get-Content -Raw -Encoding UTF8 -LiteralPath $JobFile | ConvertFrom-Json
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
$synth.SelectVoice($job.voice)
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(
    16000,
    [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
    [System.Speech.AudioFormat.AudioChannel]::Mono)
$i = 0
foreach ($t in $job.sentences) {
    $out = Join-Path $job.outdir ('s{0:D3}.wav' -f $i)
    $synth.SetOutputToWaveFile($out, $fmt)
    $synth.Speak([string]$t)
    $synth.SetOutputToNull()
    $i++
}
$synth.Dispose()
"""


def synthesize(voice: str, texts: list[str], outdir: Path) -> list[Path]:
    """Każde zdanie osobno do WAV przez System.Speech (PowerShell 5.1)."""
    if sys.platform != "win32":
        raise SystemExit("Ten skrypt wymaga Windows (System.Speech przez PowerShell).")
    exe = shutil.which("powershell") or "powershell.exe"
    job = outdir / "job.json"
    job.write_text(
        json.dumps({"voice": voice, "outdir": str(outdir), "sentences": texts}, ensure_ascii=False),
        encoding="utf-8",
    )
    script = outdir / "synth.ps1"
    script.write_text(_PS_SCRIPT, encoding="utf-8-sig")  # BOM: PS 5.1 czyta jako UTF-8
    proc = subprocess.run(
        [exe, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), str(job)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
    )
    if proc.returncode != 0:
        raise SystemExit(f"Synteza mowy nie powiodła się (PowerShell): {proc.stderr.strip()[:500]}")
    files = [outdir / f"s{i:03d}.wav" for i in range(len(texts))]
    missing = [f.name for f in files if not f.exists()]
    if missing:
        raise SystemExit(f"Brak plików po syntezie: {missing}")
    return files


def read_pcm(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (SAMPLE_RATE, 1, 2):
            raise SystemExit(f"Nieoczekiwany format WAV z TTS: {path.name}")
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")


def assemble(
    clips: list[np.ndarray], gap_ms: int = GAP_MS
) -> tuple[np.ndarray, list[tuple[int, int]]]:
    """Skleja klipy z ciszą; zwraca próbki i (start_ms, end_ms) każdego klipu.

    Czasy liczone z liczby próbek: ``ms = próbki * 1000 / SAMPLE_RATE`` (zaokrąglenie do ms).
    """
    gap = np.zeros(SAMPLE_RATE * gap_ms // 1000, dtype="<i2")
    parts: list[np.ndarray] = []
    spans: list[tuple[int, int]] = []
    pos = 0
    for n, clip in enumerate(clips):
        if n:
            parts.append(gap)
            pos += gap.size
        spans.append(
            (round(pos * 1000 / SAMPLE_RATE), round((pos + clip.size) * 1000 / SAMPLE_RATE))
        )
        parts.append(clip)
        pos += clip.size
    return np.concatenate(parts), spans


def write_wav(path: Path, pcm: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.astype("<i2").tobytes())


def build_annotation(
    lang: str, voice: str, sentences: list[Sentence], spans: list[tuple[int, int]], total: int
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "language": lang,
        "synthetic": True,
        "note": "TTS, nie reprezentatywne dla FR-07; dane osobowe wymyślone.",
        "engine": "System.Speech (PowerShell 5.1)",
        "voice": voice,
        "sample_rate": SAMPLE_RATE,
        "gap_ms": GAP_MS,
        "duration_ms": total,
        "reference_text": " ".join(s.text for s in sentences),
        "sentences": [
            {
                "index": i,
                "text": s.text,
                "start_ms": a,
                "end_ms": b,
                "has_pii": bool(s.pii),
                "pii": [
                    {"label": p.label, "text": p.text, "keys": list(p.keys), "digits": p.digits}
                    for p in s.pii
                ],
            }
            for i, (s, (a, b)) in enumerate(zip(sentences, spans, strict=True))
        ],
    }


def make(lang: str) -> tuple[Path, Path]:
    spec = LANGS[lang]
    sentences: list[Sentence] = spec["sentences"]
    t0 = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="speech-") as tmp:
        files = synthesize(spec["voice"], [s.text for s in sentences], Path(tmp))
        clips = [read_pcm(f) for f in files]
    pcm, spans = assemble(clips)
    wav = SAMPLES / f"speech_{lang}.wav"
    ann = ANNOTATIONS / f"speech_{lang}.json"
    write_wav(wav, pcm)
    ann.parent.mkdir(parents=True, exist_ok=True)
    total = round(pcm.size * 1000 / SAMPLE_RATE)
    data = build_annotation(lang, spec["voice"], sentences, spans, total)
    ann.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"perf make_speech_samples lang={lang} sentences={len(sentences)} "
          f"duration={total / 1000:.1f}s took={time.perf_counter() - t0:.1f}s")  # fmt: skip
    return wav, ann


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--lang", choices=["pl", "en", "all"], default="all")
    a = ap.parse_args(argv)
    for lang in ("pl", "en") if a.lang == "all" else (a.lang,):
        wav, ann = make(lang)
        print(f"  {wav.relative_to(ROOT)}\n  {ann.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
