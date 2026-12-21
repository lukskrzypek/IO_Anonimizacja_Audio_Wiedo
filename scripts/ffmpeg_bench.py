#!/usr/bin/env python3
"""Pomiar kodeków ffmpeg na CAŁYM fragmencie nagrania (etap E2 sesji RTX).

Dekodowanie: CPU kontra ``h264_cuvid`` (NVDEC). Kodowanie: ``libx264`` kontra ``h264_nvenc``.
Fragment jest wycinany z nagrania i skalowany filtrem ``scale`` do zadanych wysokości. Gdy
źródło jest mniejsze niż cel (np. 4K z materiału 1080p), skalowanie jest SYNTETYCZNE i wynik
ma to wprost zapisane. Kopie robocze leżą poza repozytorium i są usuwane po pomiarze.

    python scripts/ffmpeg_bench.py --input data/samples/video2.mp4 --seconds 20 \
        --heights 720 1080 2160 --output reports/ffmpeg_bench.json

Kod wyjścia != 0, gdy któryś wariant GPU (cuvid/nvenc) się nie powiódł.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = _ROOT / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from measure_common import make_clip  # noqa: E402

TIMEOUT_S = 1800.0
MODES = ("dekodowanie_cpu", "dekodowanie_cuvid", "kodowanie_libx264", "kodowanie_nvenc")


def msg(text: str) -> None:
    print(text, flush=True)


def is_inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def probe_height(executable: str, source: Path) -> int | None:
    """Wysokość pierwszego strumienia wideo (ffprobe leży obok ffmpeg)."""
    probe = shutil.which("ffprobe") or str(Path(executable).with_name("ffprobe"))
    try:
        done = subprocess.run(
            [
                probe, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=height", "-of", "csv=p=0", str(source),
            ],  # fmt: skip
            capture_output=True, check=False, timeout=60,
            text=True, encoding="utf-8", errors="replace",
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired):
        return None
    try:
        return int(done.stdout.strip().splitlines()[0])
    except (ValueError, IndexError):
        return None


def scaling_kind(source_height: int | None, target: int) -> str:
    """brak | zmniejszenie | powiekszenie (syntetyczne) | nieznane."""
    if source_height is None:
        return "nieznane"
    if target == source_height:
        return "brak"
    return "zmniejszenie" if target < source_height else "powiekszenie (syntetyczne)"


def parse_frames(progress_text: str) -> int | None:
    """Ostatnia wartość ``frame=`` z wyjścia ``-progress``."""
    frames: int | None = None
    for line in progress_text.splitlines():
        if line.startswith("frame="):
            try:
                frames = int(line.split("=", 1)[1].strip())
            except ValueError:
                continue
    return frames


def run_ffmpeg(command: list[str]) -> dict[str, Any]:
    """Uruchamia ffmpeg, mierzy czas ściany i liczbę klatek. Bez treści stderr w wyniku."""
    started = time.perf_counter()
    try:
        done = subprocess.run(
            command, capture_output=True, check=False, timeout=TIMEOUT_S,
            text=True, encoding="utf-8", errors="replace",
        )  # fmt: skip
    except subprocess.TimeoutExpired:
        return {"ok": False, "blad": "przekroczono limit czasu", "czas_s": None}
    except OSError as exc:
        return {"ok": False, "blad": f"{type(exc).__name__}", "czas_s": None}
    elapsed = time.perf_counter() - started
    if done.returncode != 0:
        tail = (done.stderr or "").strip().splitlines()[-1:] or ["brak komunikatu"]
        return {"ok": False, "blad": tail[0][:200], "czas_s": round(elapsed, 3)}
    frames = parse_frames(done.stdout or "")
    result: dict[str, Any] = {"ok": True, "czas_s": round(elapsed, 3), "klatki": frames}
    result["fps"] = round(frames / elapsed, 2) if frames and elapsed > 0 else None
    return result


def build_commands(executable: str, clip: Path, out: Path) -> dict[str, list[str]]:
    base = [executable, "-y", "-hide_banner", "-loglevel", "error", "-nostats"]
    progress = ["-progress", "pipe:1"]
    return {
        "dekodowanie_cpu": [*base, *progress, "-i", str(clip), "-an", "-f", "null", "-"],
        "dekodowanie_cuvid": [
            *base,
            *progress,
            "-c:v",
            "h264_cuvid",
            "-i",
            str(clip),
            "-an",
            "-f",
            "null",
            "-",
        ],  # fmt: skip
        "kodowanie_libx264": [
            *base,
            *progress,
            "-i",
            str(clip),
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            str(out),
        ],  # fmt: skip
        "kodowanie_nvenc": [
            *base,
            *progress,
            "-i",
            str(clip),
            "-an",
            "-c:v",
            "h264_nvenc",
            str(out),
        ],  # fmt: skip
    }


def speedups(modes: dict[str, dict[str, Any]]) -> dict[str, float | None]:
    def ratio(slow: str, fast: str) -> float | None:
        a, b = modes.get(slow, {}), modes.get(fast, {})
        if a.get("ok") and b.get("ok") and a.get("czas_s") and b.get("czas_s"):
            return round(float(a["czas_s"]) / float(b["czas_s"]), 2)
        return None

    return {
        "dekodowanie_gpu_vs_cpu": ratio("dekodowanie_cpu", "dekodowanie_cuvid"),
        "kodowanie_gpu_vs_cpu": ratio("kodowanie_libx264", "kodowanie_nvenc"),
    }


def bench_height(
    executable: str,
    source: Path,
    source_height: int | None,
    start: float,
    seconds: float,
    height: int,
    workdir: Path,
) -> dict[str, Any]:
    clip = make_clip(source, start, seconds, height, workdir)
    out = workdir / f"enc_{height}.mp4"
    modes: dict[str, dict[str, Any]] = {}
    try:
        for name, command in build_commands(executable, clip, out).items():
            msg(f"  {height}p {name} ...")
            modes[name] = run_ffmpeg(command)
            if out.exists():
                out.unlink()
            info = modes[name]
            msg(
                f"    {'ok' if info['ok'] else 'BŁĄD'}: czas {info.get('czas_s')} s, "
                f"fps {info.get('fps')}" + ("" if info["ok"] else f" ({info.get('blad')})")
            )
    finally:
        clip.unlink(missing_ok=True)
        out.unlink(missing_ok=True)
    return {
        "wysokosc": height,
        "skalowanie": scaling_kind(source_height, height),
        "skalowanie_syntetyczne": scaling_kind(source_height, height).startswith("powiekszenie"),
        "tryby": modes,
        "przyspieszenie": speedups(modes),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Nagranie źródłowe.")
    parser.add_argument("--start", type=float, default=0.0)
    parser.add_argument("--seconds", type=float, default=20.0)
    parser.add_argument("--heights", type=int, nargs="+", default=[720, 1080, 2160])
    parser.add_argument("--workdir", type=Path, help="Katalog roboczy (poza repozytorium).")
    parser.add_argument("--output", type=Path, default=Path("reports/ffmpeg_bench.json"))
    args = parser.parse_args(argv)

    if args.seconds <= 0 or any(h <= 0 for h in args.heights):
        print("--seconds i --heights muszą być dodatnie.", file=sys.stderr)
        return 1
    if not args.input.is_file():
        print(f"Brak pliku wejściowego: {args.input.name}", file=sys.stderr)
        return 1
    executable = shutil.which("ffmpeg")
    if executable is None:
        print(
            "Nie znaleziono ffmpeg na PATH. Zainstaluj FFmpeg i dodaj go do PATH.", file=sys.stderr
        )
        return 1
    base_dir = args.workdir if args.workdir is not None else Path(tempfile.gettempdir())
    if is_inside(base_dir, _ROOT):
        print("Katalog roboczy musi leżeć poza repozytorium.", file=sys.stderr)
        return 1
    base_dir.mkdir(parents=True, exist_ok=True)

    source_height = probe_height(executable, args.input)
    results: list[dict[str, Any]] = []
    workdir = Path(tempfile.mkdtemp(prefix="ffbench-", dir=base_dir))
    try:
        for height in args.heights:
            msg(f"Fragment {args.seconds:.0f} s, {height}p:")
            results.append(
                bench_height(
                    executable, args.input, source_height, args.start, args.seconds, height, workdir
                )
            )
    finally:
        shutil.rmtree(workdir, ignore_errors=True)

    gpu_failed = [
        f"{r['wysokosc']}p {name}"
        for r in results
        for name in ("dekodowanie_cuvid", "kodowanie_nvenc")
        if not r["tryby"].get(name, {}).get("ok")
    ]
    payload = {
        "data": date.today().isoformat(),
        "zrodlo": args.input.name,
        "zrodlo_wysokosc": source_height,
        "fragment_s": args.seconds,
        "uwagi": (
            "Czas to czas ściany całego fragmentu. Kodowanie obejmuje dekodowanie CPU wejścia "
            "(takie samo w obu wariantach). Skalowanie w górę jest syntetyczne (filtr scale)."
        ),
        "wyniki": results,
        "bledy_gpu": gpu_failed,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    msg(f"Zapisano: {args.output}")
    if gpu_failed:
        print("BŁĄD: nie powiodły się warianty GPU: " + ", ".join(gpu_failed), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
