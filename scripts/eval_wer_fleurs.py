#!/usr/bin/env python3
"""WER na FLEURS (pl_pl / en_us, split test) dla wybranego modelu Whisper.

Układ: ``<fleurs-dir>/<pl_pl|en_us>/test.tsv`` oraz ``audio/test/*.wav``.
Transkrypcja nie jest zapisywana ani logowana: w JSONL zostaje tylko id, WER i czasy.

    python scripts/eval_wer_fleurs.py --fleurs-dir data/samples/public/fleurs \\
        --lang pl --model small --compute-type int8_float16 --out wynik.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))
sys.path.insert(0, str(_ROOT / "scripts"))

from measure_common import (  # noqa: E402
    PeakVram,
    emit_actual_profile,
    install_probes,
    register_nvidia_dlls,
)

register_nvidia_dlls()
install_probes()

LANG_DIR = {"pl": "pl_pl", "en": "en_us"}


def load_items(fleurs_dir: Path, lang: str, limit: int | None) -> list[dict[str, str]]:
    folder = fleurs_dir / LANG_DIR[lang]
    tsv = folder / "test.tsv"
    audio_dir = folder / "audio" / "test"
    if not tsv.is_file():
        raise SystemExit(f"Brak {tsv.as_posix().split('fleurs')[-1]}: pobierz FLEURS.")
    items: list[dict[str, str]] = []
    for line in tsv.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        file_name = parts[1]
        raw = parts[2]
        norm = parts[3] if len(parts) > 3 else raw
        wav = audio_dir / file_name
        if not wav.is_file():
            wav = audio_dir / Path(file_name).name
        items.append(
            {
                "id": parts[0],
                "wav": str(wav),
                "raw": raw,
                "norm": norm,
            }
        )
        if limit is not None and len(items) >= limit:
            break
    if not items:
        raise SystemExit("Brak wierszy w test.tsv FLEURS.")
    return items


def _done_ids(path: Path) -> set[str]:
    if not path.is_file():
        return set()
    done: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if "id" in row:
            done.add(str(row["id"]))
    return done


def transcribe(model: Any, wav: Path, lang: str) -> tuple[str, float]:
    started = time.perf_counter()
    segments, _info = model.transcribe(str(wav), language=lang, beam_size=1)
    text = " ".join(seg.text.strip() for seg in segments).strip()
    return text, time.perf_counter() - started


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fleurs-dir", type=Path, required=True)
    parser.add_argument("--lang", choices=["pl", "en"], required=True)
    parser.add_argument("--model", default="small")
    parser.add_argument("--compute-type", default="int8_float16")
    parser.add_argument("--device", default="cuda", choices=["cpu", "cuda"])
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--model-dir", type=Path, default=_ROOT / "models")
    args = parser.parse_args(argv)
    emit_actual_profile("gpu" if args.device == "cuda" else "dev")

    from faster_whisper import WhisperModel

    from audio.wer import wer

    items = load_items(args.fleurs_dir, args.lang, args.limit)
    jsonl = args.out.with_suffix(".jsonl")
    jsonl.parent.mkdir(parents=True, exist_ok=True)
    done = _done_ids(jsonl)
    vram = PeakVram()
    vram.__enter__()  # szczyt obejmuje ładowanie modelu i całą transkrypcję
    load_started = time.perf_counter()
    model = WhisperModel(
        args.model,
        device=args.device,
        compute_type=args.compute_type,
        download_root=str(args.model_dir),
        local_files_only=True,
    )
    load_s = time.perf_counter() - load_started
    audio_s = 0.0
    wall_s = 0.0
    raw_err = 0
    raw_ref = 0
    norm_err = 0
    norm_ref = 0
    with jsonl.open("a", encoding="utf-8") as handle:
        for item in items:
            if item["id"] in done:
                continue
            wav = Path(item["wav"])
            if not wav.is_file():
                print(f"Brak nagrania FLEURS id={item['id']}.", file=sys.stderr)
                return 1
            hyp, elapsed = transcribe(model, wav, args.lang)
            raw = wer(item["raw"], hyp, do_normalize=False)
            # normalizator z src/audio na referencji i hipotezie (ta sama zasada co w pipeline)
            norm = wer(item["raw"], hyp, do_normalize=True)
            # długość z czasu ściany nie jest długością nagrania; bierzemy z transkrypcji info
            duration = elapsed  # zapas, nadpiszemy jeśli da się odczytać
            try:
                import wave

                with wave.open(str(wav), "rb") as wf:
                    duration = wf.getnframes() / float(wf.getframerate() or 1)
            except Exception:  # noqa: BLE001
                duration = elapsed
            row = {
                "id": item["id"],
                "wer_surowy": raw.wer,
                "wer_znormalizowany": norm.wer,
                "bledy_surowe": raw.errors,
                "slowa_surowe": raw.ref_words,
                "bledy_norm": norm.errors,
                "slowa_norm": norm.ref_words,
                "czas_s": round(elapsed, 3),
                "audio_s": round(duration, 3),
            }
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
    wanted = {item["id"] for item in items}
    for line in jsonl.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(row.get("id")) not in wanted:
            continue
        audio_s += float(row.get("audio_s") or 0)
        wall_s += float(row.get("czas_s") or 0)
        raw_err += int(row.get("bledy_surowe") or 0)
        raw_ref += int(row.get("slowa_surowe") or 0)
        norm_err += int(row.get("bledy_norm") or 0)
        norm_ref += int(row.get("slowa_norm") or 0)
    vram.__exit__(None, None, None)
    summary = {
        "model": args.model,
        "compute_type": args.compute_type,
        "device": args.device,
        "lang": args.lang,
        "n": len(items),
        "wer_surowy": (raw_err / raw_ref) if raw_ref else None,
        "wer_znormalizowany": (norm_err / norm_ref) if norm_ref else None,
        "rtf": (wall_s / audio_s) if audio_s else None,
        "ladowanie_modelu_s": round(load_s, 2),
        "vram_szczyt_mb": None if vram.peak_mb is None else round(vram.peak_mb, 1),
        "vram_przyrost_mb": None if vram.delta_mb is None else round(vram.delta_mb, 1),
        "normalizator": "src/audio/wer.py normalize (referencja surowa FLEURS i hipoteza)",
        "jsonl": jsonl.name,
    }
    args.out.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(json.dumps({k: summary[k] for k in summary if k != "jsonl"}, ensure_ascii=False))
    print(f"Zapisano {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
