#!/usr/bin/env python3
"""WER na FLEURS (pl_pl / en_us, split test) dla wybranego modelu Whisper.

Akceptowane układy: ``<fleurs-dir>/<lang>/test.tsv``, ``<fleurs-dir>/data/<lang>/test.tsv``
(z ``audio/test/*.wav`` lub ``audio/test.tar.gz``) oraz
``<fleurs-dir>/parquet-data/<lang>/test-*.parquet``.
Transkrypcja nie jest zapisywana ani logowana: w JSONL zostaje tylko id, WER i czasy.

    python scripts/eval_wer_fleurs.py --fleurs-dir data/samples/public/fleurs \\
        --lang pl --model small --compute-type int8_float16 --out wynik.json
"""

from __future__ import annotations

import argparse
import json
import sys
import tarfile
import tempfile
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


def fleurs_candidates(fleurs_dir: Path, lang_code: str) -> list[Path]:
    """Wszystkie akceptowane ścieżki FLEURS dla danego kodu języka (pl_pl / en_us)."""
    return [
        fleurs_dir / lang_code / "test.tsv",
        fleurs_dir / "data" / lang_code / "test.tsv",
        fleurs_dir / "parquet-data" / lang_code / "test-*.parquet",
    ]


def fleurs_exists(fleurs_dir: Path, lang_code: str) -> bool:
    """Czy istnieje co najmniej jeden akceptowany układ FLEURS dla języka."""
    direct, nested, parquet_glob = fleurs_candidates(fleurs_dir, lang_code)
    if direct.is_file() or nested.is_file():
        return True
    return parquet_glob.parent.is_dir() and any(parquet_glob.parent.glob(parquet_glob.name))


def fleurs_checked_paths_text(fleurs_dir: Path, lang_code: str) -> str:
    return ", ".join(str(p) for p in fleurs_candidates(fleurs_dir, lang_code))


def detect_fleurs_source(fleurs_dir: Path, lang_code: str) -> tuple[str, Path, list[Path]]:
    """Wybiera źródło FLEURS w kolejności: tsv (+wav/tar.gz), potem parquet."""
    direct, nested, parquet_glob = fleurs_candidates(fleurs_dir, lang_code)
    fallback_tsv: Path | None = None
    for tsv in (direct, nested):
        if not tsv.is_file():
            continue
        audio_dir = tsv.parent / "audio" / "test"
        tar_gz = tsv.parent / "audio" / "test.tar.gz"
        if audio_dir.is_dir() and any(audio_dir.glob("*.wav")):
            return "tsv+wav", tsv, [audio_dir]
        if tar_gz.is_file():
            return "tsv+tar.gz", tsv, [tar_gz]
        if fallback_tsv is None:
            fallback_tsv = tsv
    parquets = (
        sorted(parquet_glob.parent.glob(parquet_glob.name)) if parquet_glob.parent.is_dir() else []
    )
    if parquets:
        return "parquet", parquets[0].parent, parquets
    if fallback_tsv is not None:
        return "tsv+wav", fallback_tsv, [fallback_tsv.parent / "audio" / "test"]
    checked = fleurs_checked_paths_text(fleurs_dir, lang_code)
    raise SystemExit(f"Brak FLEURS ({lang_code}); sprawdzono: {checked}.")


def _read_tsv_rows(tsv: Path, limit: int | None) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for line in tsv.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        raw = parts[2]
        norm = parts[3] if len(parts) > 3 else raw
        rows.append({"id": parts[0], "file_name": parts[1], "raw": raw, "norm": norm})
        if limit is not None and len(rows) >= limit:
            break
    if not rows:
        raise SystemExit("Brak wierszy w test.tsv FLEURS.")
    return rows


def _extract_from_tar(tar_path: Path, wanted_names: set[str], dest_dir: Path) -> dict[str, Path]:
    extracted: dict[str, Path] = {}
    remaining = set(wanted_names)
    with tarfile.open(tar_path, "r:gz") as archive:
        for member in archive:
            if not member.isfile():
                continue
            base = Path(member.name).name
            if base not in remaining:
                continue
            src = archive.extractfile(member)
            if src is None:
                continue
            out = dest_dir / base
            out.write_bytes(src.read())
            extracted[base] = out
            remaining.remove(base)
            if not remaining:
                break
    return extracted


def _load_parquet_items(
    parquets: list[Path], limit: int | None, work_dir: Path
) -> list[dict[str, str]]:
    try:
        import pyarrow.parquet as pq  # type: ignore[import-not-found]
    except ImportError as exc:
        raise SystemExit(
            "Odczyt FLEURS z formatu parquet wymaga pakietu pyarrow (pip install pyarrow)."
        ) from exc
    items: list[dict[str, str]] = []
    for pq_path in parquets:
        table = pq.read_table(pq_path)
        for idx, row in enumerate(table.to_pylist()):
            raw = str(row.get("raw_transcription") or row.get("transcription") or "")
            norm = str(row.get("transcription") or raw)
            audio = row.get("audio")
            wav_path = work_dir / f"{len(items)}_{idx}.wav"
            if isinstance(audio, dict) and audio.get("bytes") is not None:
                name = Path(str(audio.get("path") or wav_path.name)).name
                wav_path = work_dir / f"{len(items)}_{name}"
                wav_path.write_bytes(bytes(audio["bytes"]))
            elif isinstance(audio, (bytes, bytearray)):
                wav_path.write_bytes(bytes(audio))
            items.append(
                {
                    "id": str(row.get("id", len(items))),
                    "wav": str(wav_path),
                    "raw": raw,
                    "norm": norm,
                }
            )
            if limit is not None and len(items) >= limit:
                return items
    if not items:
        raise SystemExit("Brak wierszy w plikach parquet FLEURS.")
    return items


def load_items(
    fleurs_dir: Path, lang: str, limit: int | None, *, work_dir: Path | None = None
) -> tuple[str, Path, list[dict[str, str]]]:
    lang_code = LANG_DIR[lang]
    fmt, source, aux = detect_fleurs_source(fleurs_dir, lang_code)
    if fmt == "tsv+wav":
        rows = _read_tsv_rows(source, limit)
        audio_dir = aux[0]
        items: list[dict[str, str]] = []
        for row in rows:
            wav = audio_dir / row["file_name"]
            if not wav.is_file():
                wav = audio_dir / Path(row["file_name"]).name
            items.append({"id": row["id"], "wav": str(wav), "raw": row["raw"], "norm": row["norm"]})
        return fmt, source, items
    if work_dir is None:
        raise RuntimeError("Format wymaga katalogu tymczasowego work_dir.")
    if fmt == "tsv+tar.gz":
        rows = _read_tsv_rows(source, limit)
        wanted = {Path(row["file_name"]).name for row in rows}
        extracted = _extract_from_tar(aux[0], wanted, work_dir)
        items = []
        for row in rows:
            base = Path(row["file_name"]).name
            wav = extracted.get(base, work_dir / base)
            items.append({"id": row["id"], "wav": str(wav), "raw": row["raw"], "norm": row["norm"]})
        return fmt, source, items
    return fmt, source, _load_parquet_items(aux, limit, work_dir)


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


def _read_wav_16k(wav: Path) -> tuple[Any, float | None]:
    """Wczytuje WAV (PCM int16/32 i IEEE float32/64) do float32 16 kHz mono + czas [s]."""
    import struct

    import numpy as np

    raw = wav.read_bytes()
    if len(raw) < 12 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        return str(wav), None
    fmt_tag = channels = rate = bits = 0
    data_chunk: bytes | None = None
    pos = 12
    while pos + 8 <= len(raw):
        chunk_id = raw[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", raw, pos + 4)[0]
        pos += 8
        chunk = raw[pos : pos + chunk_size]
        pos += chunk_size + (chunk_size & 1)
        if chunk_id == b"fmt " and len(chunk) >= 16:
            fmt_tag, channels, rate, _br, _align, bits = struct.unpack_from("<HHIIHH", chunk, 0)
        elif chunk_id == b"data":
            data_chunk = chunk
    if data_chunk is None or channels <= 0 or rate <= 0:
        return str(wav), None
    if fmt_tag == 1 and bits == 16:
        audio = np.frombuffer(data_chunk, dtype="<i2").astype(np.float32) / 32768.0
    elif fmt_tag == 1 and bits == 32:
        audio = np.frombuffer(data_chunk, dtype="<i4").astype(np.float32) / 2147483648.0
    elif fmt_tag == 3 and bits == 32:
        audio = np.frombuffer(data_chunk, dtype="<f4").astype(np.float32)
    elif fmt_tag == 3 and bits == 64:
        audio = np.frombuffer(data_chunk, dtype="<f8").astype(np.float32)
    else:
        return str(wav), None
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    duration = float(audio.size) / float(rate)
    if rate != 16000 and audio.size > 0:
        target = max(1, int(round(audio.size * 16000 / rate)))
        x_old = np.linspace(0.0, 1.0, audio.size, endpoint=False)
        x_new = np.linspace(0.0, 1.0, target, endpoint=False)
        audio = np.interp(x_new, x_old, audio).astype(np.float32)
    return audio, duration


def transcribe(model: Any, wav: Path, lang: str) -> tuple[str, float, float | None]:
    started = time.perf_counter()
    audio_input, duration = _read_wav_16k(wav)
    segments, _info = model.transcribe(audio_input, language=lang, beam_size=1)
    text = " ".join(seg.text.strip() for seg in segments).strip()
    return text, time.perf_counter() - started, duration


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

    jsonl = args.out.with_suffix(".jsonl")
    jsonl.parent.mkdir(parents=True, exist_ok=True)
    done = _done_ids(jsonl)
    audio_s = 0.0
    wall_s = 0.0
    raw_err = 0
    raw_ref = 0
    norm_err = 0
    norm_ref = 0
    with tempfile.TemporaryDirectory(prefix="fleurs_") as tmp:
        fmt, source, items = load_items(args.fleurs_dir, args.lang, args.limit, work_dir=Path(tmp))
        print(f"FLEURS ({LANG_DIR[args.lang]}): użyto formatu {fmt} ({source})")
        vram = PeakVram()
        vram.__enter__()  # szczyt obejmuje ładowanie modelu i całą transkrypcję
        try:
            load_started = time.perf_counter()
            model = WhisperModel(
                args.model,
                device=args.device,
                compute_type=args.compute_type,
                download_root=str(args.model_dir),
                local_files_only=True,
            )
            load_s = time.perf_counter() - load_started
            with jsonl.open("a", encoding="utf-8") as handle:
                for item in items:
                    if item["id"] in done:
                        continue
                    wav = Path(item["wav"])
                    if not wav.is_file():
                        print(f"Brak nagrania FLEURS id={item['id']}.", file=sys.stderr)
                        return 1
                    hyp, elapsed, wav_duration = transcribe(model, wav, args.lang)
                    raw = wer(item["raw"], hyp, do_normalize=False)
                    # normalizator z src/audio na referencji i hipotezie
                    norm = wer(item["raw"], hyp, do_normalize=True)
                    duration = wav_duration if wav_duration is not None else elapsed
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
        finally:
            vram.__exit__(None, None, None)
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
    summary = {
        "model": args.model,
        "compute_type": args.compute_type,
        "device": args.device,
        "lang": args.lang,
        "format": fmt,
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
