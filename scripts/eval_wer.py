#!/usr/bin/env python3
"""Liczy WER surowy i znormalizowany (z liczbą podstawień, usunięć i wstawień).

Przykłady:
    python scripts/eval_wer.py ref.txt hyp.txt
    python scripts/eval_wer.py "mam 2 koty" "mam dwa koty" --text --normalize-numbers
    python scripts/eval_wer.py ref.txt hyp.txt --out wynik.json --max-wer 0.25
    python scripts/eval_wer.py --wav data/samples/speech_pl.wav --model base --model-dir models \
        --normalize-numbers
Tryb --wav transkrybuje nagranie, bierze referencję z adnotacji i podaje też RTF (bez czasu
ładowania modelu). Treść nagrania nie jest wypisywana ani zapisywana.
Normalizacja: małe litery, bez interpunkcji (--no-normalize: progiem i wynikiem głównym jest
WER surowy).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import numpy as np  # noqa: E402

from audio import AudioSettings, FasterWhisperTranscriber, Transcriber  # noqa: E402
from audio.audio_io import decode_16k_mono, open_as_wav  # noqa: E402
from audio.text_normalize import normalize_text  # noqa: E402
from audio.wer import WerResult, wer  # noqa: E402

_WARMUP_SAMPLES = 16000


class _InputError(Exception):
    """Błędne wejście; komunikat po polsku, bez ścieżek."""


def _make_transcriber(model: str | None, model_dir: str | None) -> Transcriber:
    return FasterWhisperTranscriber(AudioSettings(model=model, model_dir=model_dir))


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8-sig")  # PowerShell 5.1 dodaje BOM
    except OSError as exc:
        raise _InputError("Nie udało się odczytać pliku wejściowego.") from exc
    except UnicodeDecodeError as exc:
        raise _InputError("Plik wejściowy musi być zapisany w UTF-8.") from exc


def _annotation(path: Path) -> tuple[str, str]:
    """(tekst referencyjny, język) z adnotacji próbki."""
    try:
        data = json.loads(_read(str(path)))
        return str(data["reference_text"]), str(data["language"])
    except (ValueError, KeyError, TypeError) as exc:
        raise _InputError("Adnotacja nie jest poprawnym plikiem JSON próbki.") from exc


def _transcribe(wav: str, language: str, transcriber: Transcriber) -> tuple[str, float, float]:
    """(transkrypcja, czas ASR w s, długość nagrania w s)."""
    with open_as_wav(wav) as (wav_path, info):
        pcm = decode_16k_mono(wav_path)
    transcriber.transcribe(np.zeros(_WARMUP_SAMPLES, dtype=np.float32), language)  # ładuje model
    start = time.perf_counter()
    words = transcriber.transcribe(pcm, language)
    return " ".join(w.text for w in words), time.perf_counter() - start, info.duration_s


def _as_dict(r: WerResult) -> dict[str, Any]:
    return {
        "wer": r.wer,
        "substitutions": r.substitutions,
        "deletions": r.deletions,
        "insertions": r.insertions,
        "ref_words": r.ref_words,
    }


def _line(name: str, r: WerResult) -> str:
    if r.wer is None:
        return f"{name}: n/a (pusta referencja), wstawień: {r.insertions}"
    return (
        f"{name}: {r.wer * 100:.2f}% (S={r.substitutions} D={r.deletions} "
        f"I={r.insertions}, słów w referencji: {r.ref_words})"
    )


def _write_json(path: Path, payload: dict[str, Any], inputs: list[str]) -> None:
    if any(path.resolve() == Path(i).resolve() for i in inputs):
        raise _InputError("Plik wynikowy nie może być plikiem wejściowym.")
    tmp: str | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", newline="\n", dir=path.parent, delete=False, suffix=".tmp"
        ) as handle:
            tmp = handle.name
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(tmp, path)
    except OSError as exc:
        raise _InputError("Nie udało się zapisać pliku wynikowego.") from exc
    finally:
        if tmp and os.path.exists(tmp):
            os.unlink(tmp)


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("reference", nargs="?", help="plik z referencją (albo tekst z --text)")
    ap.add_argument("hypothesis", nargs="?", help="plik z transkrypcją (albo tekst z --text)")
    ap.add_argument("--text", action="store_true", help="argumenty są tekstem, nie ścieżkami")
    ap.add_argument("--wav", help="nagranie do transkrypcji (zamiast referencji i transkrypcji)")
    ap.add_argument("--annotation", help="domyślnie data/samples/annotations/<nazwa>.json")
    ap.add_argument("--model", help="model ASR dla --wav, np. base albo small")
    ap.add_argument("--model-dir", help="katalog z pobranymi modelami")
    ap.add_argument("--language", choices=["pl", "en"], help="domyślnie pl lub z adnotacji")
    ap.add_argument("--normalize-numbers", action="store_true", help="cyfry na słowa")
    ap.add_argument("--no-normalize", action="store_true")
    ap.add_argument("--json", action="store_true", help="wynik jako JSON na ekran")
    ap.add_argument("--out", help="zapisz wynik do pliku JSON")
    ap.add_argument("--max-wer", type=float, help="próg; powyżej niego kod wyjścia 1")
    return ap


def _evaluate(a: argparse.Namespace) -> tuple[dict[str, Any], WerResult, list[str]]:
    extra: dict[str, Any] = {}
    if a.wav:
        stem = Path(a.wav).stem
        ann = Path(a.annotation or ROOT / "data" / "samples" / "annotations" / f"{stem}.json")
        reference, annotated = _annotation(ann)
        language = a.language or annotated
        if language not in ("pl", "en"):
            raise _InputError("Język musi być 'pl' albo 'en'.")
        transcriber = _make_transcriber(a.model, a.model_dir)
        hypothesis, asr_s, audio_s = _transcribe(a.wav, language, transcriber)
        extra = {
            "model": str(getattr(getattr(transcriber, "settings", None), "model", a.model)),
            "audio_s": round(audio_s, 2),
            "asr_s": round(asr_s, 2),
            "rtf": round(asr_s / audio_s, 3) if audio_s else None,
        }
        inputs = [a.wav, str(ann)]
    else:
        language = a.language or "pl"
        inputs = [] if a.text else [a.reference, a.hypothesis]
        reference = a.reference if a.text else _read(a.reference)
        hypothesis = a.hypothesis if a.text else _read(a.hypothesis)

    raw = wer(reference, hypothesis, do_normalize=False)
    normalized = wer(
        normalize_text(reference, language, numbers=a.normalize_numbers),
        normalize_text(hypothesis, language, numbers=a.normalize_numbers),
        do_normalize=False,
    )
    main_result = raw if a.no_normalize else normalized
    payload = {
        **_as_dict(main_result),
        "raw": _as_dict(raw),
        "normalized": _as_dict(normalized),
        "language": language,
        "numbers_normalized": a.normalize_numbers,
        **extra,
    }
    return payload, main_result, inputs


def main(argv: list[str] | None = None) -> int:
    ap = _parser()
    a = ap.parse_args(argv)
    pair = [a.reference, a.hypothesis]
    if a.wav and any(x is not None for x in pair):
        ap.error("podaj --wav albo parę referencja/transkrypcja, nie oba naraz")
    if not a.wav and any(x is None for x in pair):
        ap.error("podaj referencję i transkrypcję albo --wav")
    try:
        payload, result, inputs = _evaluate(a)
        if a.out:
            _write_json(Path(a.out), payload, inputs)
    except _InputError as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        return 2

    if a.json:
        print(json.dumps(payload, ensure_ascii=False))
    else:
        raw, normalized = WerResult(**payload["raw"]), WerResult(**payload["normalized"])
        print(_line("WER surowy", raw))
        print(_line("WER znormalizowany", normalized))
        print(_line("WER", result))
        if "rtf" in payload:
            print(f"model={payload['model']} RTF={payload['rtf']} ASR={payload['asr_s']}s")
    return 1 if a.max_wer is not None and result.wer is not None and result.wer > a.max_wer else 0


if __name__ == "__main__":
    raise SystemExit(main())
