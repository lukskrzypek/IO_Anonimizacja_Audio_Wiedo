#!/usr/bin/env python3
"""Mierzy WER i recall danych osobowych na nagraniu z adnotacją (patrz make_speech_samples.py).

    python scripts/eval_audio_pii.py data/samples/speech_pl.wav --lang pl --profile dev \
        --model-dir models [--json] [--save-hyp transkrypcja.txt]

Wynik:
  - WER transkrypcji wobec `reference_text` z adnotacji (normalizacja jak w `audio.wer`),
  - recall na poziomie WYPOWIEDZI: zdanie z danymi osobowymi uznane za wykryte, gdy jakakolwiek
    detekcja `process_audio` nakłada się na jego przedział czasu (czasy z adnotacji),
  - recall na poziomie DANYCH: pojedyncza dana (imię, telefon, adres, e-mail) wykryta, gdy jej
    słowa kluczowe lub cyfry są objęte zakresami `find_pii` w danym zdaniu,
  - detekcje poza zdaniami z danymi osobowymi (fałszywe alarmy),
  - listę pominiętych danych razem z tym, co usłyszał ASR w tym zdaniu.
Nic nie zmienia w logice detekcji: tylko mierzy. Nagrania syntetyczne (TTS) i ich dane są
zmyślone, więc wypisanie treści jest bezpieczne; dla prawdziwych nagrań użyj `--no-text`.
"""

from __future__ import annotations

import argparse
import difflib
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from audio import AudioSettings, FasterWhisperTranscriber, JobConfig, Word  # noqa: E402
from audio import process_audio_timed as process  # noqa: E402
from audio.pii import _digits_of, find_pii  # noqa: E402
from audio.wer import normalize, wer  # noqa: E402


class _Cached:
    """Zwraca gotowe słowa ASR, żeby transkrybować raz, a przejść pełnym `process_audio`."""

    def __init__(self, words: list[Word]) -> None:
        self.words = words

    def transcribe(self, audio: Any, language: str) -> list[Word]:
        return self.words


def sentence_of(sentences: list[dict[str, Any]], ms: float) -> int:
    best, dist = 0, float("inf")
    for s in sentences:
        d = 0.0 if s["start_ms"] <= ms <= s["end_ms"] else min(
            abs(ms - s["start_ms"]), abs(ms - s["end_ms"])
        )  # fmt: skip
        if d < dist:
            best, dist = s["index"], d
    return best


def close(key: str, tokens: set[str], cutoff: float = 0.85) -> bool:
    """Klucz pasuje do tokenu, także przy drobnej pomyłce ASR (np. „wiśniewski”/„wiesniewski”)."""
    return any(difflib.SequenceMatcher(None, key, t).ratio() >= cutoff for t in tokens)


def evaluate(
    wav: Path, ann: dict[str, Any], settings: AudioSettings, language: str
) -> dict[str, Any]:
    sentences: list[dict[str, Any]] = ann["sentences"]
    transcriber = FasterWhisperTranscriber(settings)
    cfg = JobConfig(scope=["audio"], language=language)

    from audio.audio_io import decode_16k_mono, open_as_wav

    with open_as_wav(str(wav)) as (wav_path, _info):
        pcm = decode_16k_mono(wav_path)
    t0 = time.perf_counter()
    words = transcriber.transcribe(pcm, language)
    asr_s = time.perf_counter() - t0

    hyp = " ".join(w.text for w in words)
    w = wer(ann["reference_text"], hyp)

    with tempfile.TemporaryDirectory() as tmp:
        dets, stats = process(
            str(wav), str(Path(tmp) / "out.wav"), cfg, settings=settings, transcriber=_Cached(words)
        )

    # --- poziom wypowiedzi (czasy z adnotacji) ---
    pii_sents = [s for s in sentences if s["has_pii"]]

    def overlaps(s: dict[str, Any]) -> list[Any]:
        return [d for d in dets if d.start_ms < s["end_ms"] and d.end_ms > s["start_ms"]]

    utt_found = [s["index"] for s in pii_sents if overlaps(s)]
    stray = [d for d in dets if not any(d in overlaps(s) for s in pii_sents)]

    # --- poziom danych ---
    spans = find_pii(words, language)
    per_sentence: dict[int, list[Any]] = {s["index"]: [] for s in sentences}
    for sp in spans:
        mid = (words[sp.first].start_ms + words[sp.last].end_ms) / 2
        per_sentence[sentence_of(sentences, mid)].append(sp)
    heard: dict[int, list[str]] = {s["index"]: [] for s in sentences}
    for wd in words:
        heard[sentence_of(sentences, (wd.start_ms + wd.end_ms) / 2)].append(wd.text)

    items: list[dict[str, Any]] = []
    for s in pii_sents:
        sps = per_sentence[s["index"]]
        union = {
            t for sp in sps for wd in words[sp.first : sp.last + 1] for t in normalize(wd.text)
        }
        span_digits = [
            "".join(_digits_of(wd.text) or "" for wd in words[sp.first : sp.last + 1]) for sp in sps
        ]
        for p in s["pii"]:
            covered = 0
            if p["digits"]:
                ok = p["digits"] in span_digits or p["digits"] in "".join(span_digits)
            else:
                covered = sum(close(k, union) for k in p["keys"])
                ok = covered == len(p["keys"])
            items.append(
                {
                    "sentence": s["index"],
                    "label": p["label"],
                    "text": p["text"],
                    "found": ok,
                    "keys_covered": f"{covered}/{len(p['keys'])}" if p["keys"] else "n/d",
                    "detected_labels": [sp.label for sp in sps],
                    "heard": " ".join(heard[s["index"]]),
                }
            )

    def rate(found: int, total: int) -> float | None:
        return found / total if total else None

    labels = sorted({i["label"] for i in items})
    return {
        "audio_s": stats.audio_s,
        "model": settings.resolved().model,
        "device": transcriber.device,
        "asr_s": asr_s,
        "wer": w.wer,
        "ref_words": w.ref_words,
        "substitutions": w.substitutions,
        "deletions": w.deletions,
        "insertions": w.insertions,
        "hypothesis": hyp,
        "utterance_recall": rate(len(utt_found), len(pii_sents)),
        "utterances_found": len(utt_found),
        "utterances_total": len(pii_sents),
        "stray_detections": len(stray),
        "detections": len(dets),
        "item_recall": rate(sum(i["found"] for i in items), len(items)),
        "items_found": sum(i["found"] for i in items),
        "items_total": len(items),
        "per_label": {
            lab: [
                sum(i["found"] for i in items if i["label"] == lab),
                sum(1 for i in items if i["label"] == lab),
            ]
            for lab in labels
        },  # fmt: skip
        "missed": [i for i in items if not i["found"]],
    }


def pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("wav")
    ap.add_argument("--annotation", help="domyślnie data/samples/annotations/<nazwa>.json")
    ap.add_argument("--lang", choices=["pl", "en"])
    ap.add_argument("--profile", default="dev", choices=["dev", "gpu"])
    ap.add_argument("--model")
    ap.add_argument("--model-dir")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--save-hyp", help="zapisz transkrypcję do pliku (zawiera treść nagrania!)")
    ap.add_argument(
        "--no-text", action="store_true", help="nie wypisuj treści (prawdziwe nagrania)"
    )
    a = ap.parse_args(argv)

    wav = Path(a.wav)
    ann_path = (
        Path(a.annotation)
        if a.annotation
        else Path(__file__).resolve().parents[1]
        / "data"
        / "samples"
        / "annotations"
        / f"{wav.stem}.json"
    )
    ann = json.loads(ann_path.read_text(encoding="utf-8"))
    lang = a.lang or ann["language"]
    settings = AudioSettings(profile=a.profile, model=a.model, model_dir=a.model_dir)
    r = evaluate(wav, ann, settings, lang)
    if a.save_hyp:
        Path(a.save_hyp).write_text(r["hypothesis"] + "\n", encoding="utf-8")
    if a.no_text:
        r.pop("hypothesis")
        r["missed"] = [
            {k: v for k, v in m.items() if k in ("sentence", "label")} for m in r["missed"]
        ]

    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0
    print(f"próbka: {wav.name} ({lang}), model={r['model']} device={r['device']}, "
          f"audio={r['audio_s']:.1f}s, ASR={r['asr_s']:.2f}s")  # fmt: skip
    print(f"WER: {pct(r['wer'])} (S={r['substitutions']} D={r['deletions']} "
          f"I={r['insertions']}, słów w referencji: {r['ref_words']})")  # fmt: skip
    print(f"recall wypowiedzi z danymi osobowymi: {pct(r['utterance_recall'])} "
          f"({r['utterances_found']}/{r['utterances_total']})")  # fmt: skip
    print(
        f"recall danych osobowych: {pct(r['item_recall'])} ({r['items_found']}/{r['items_total']})"
    )
    for lab, (f, t) in r["per_label"].items():
        print(f"  {lab}: {f}/{t}")
    print(f"detekcje: {r['detections']}, poza zdaniami z danymi osobowymi: {r['stray_detections']}")
    for m in r["missed"]:
        extra = ""
        if not a.no_text:
            extra = (
                f" '{m['text']}' (ASR usłyszał: {m['heard']!r}, wykryto: {m['detected_labels']}, "
                f"słowa kluczowe objęte: {m['keys_covered']})"
            )
        print(f"POMINIĘTE: zdanie {m['sentence']} [{m['label']}]{extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
