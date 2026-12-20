"""Krótkie próbki wideo 720p i 1080p generowane przez FFmpeg.

Uruchomienie z katalogu repozytorium:

    python scripts/make_samples.py --output data/samples
"""

from __future__ import annotations

import argparse
import logging
import math
import shutil
import subprocess
import sys
import time
from pathlib import Path

perf_logger = logging.getLogger("perf")

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_FFMPEG_MISSING = "Nie znaleziono programu ffmpeg. Zainstaluj FFmpeg i dodaj go do PATH."
_FFMPEG_FAILED = "Nie udało się wygenerować próbki."
_DURATION = "Długość próbki musi być większa od 0 i nie większa niż 30 sekund."
_FPS = "Liczba klatek na sekundę musi być liczbą całkowitą od 1 do 60."

SAMPLE_SIZES: tuple[tuple[str, int, int], ...] = (
    ("sample_720p.mp4", 1280, 720),
    ("sample_1080p.mp4", 1920, 1080),
)


class SampleError(Exception):
    """Błąd generowania próbki. ``message_pl`` jest komunikatem dla użytkownika."""

    def __init__(self, message_pl: str) -> None:
        super().__init__(message_pl)
        self.message_pl = message_pl


def make_samples(
    output_dir: Path,
    *,
    duration_s: float = 3.0,
    fps: int = 25,
) -> list[Path]:
    """Zapisuje dwie krótkie próbki H.264 (720p i 1080p) i zwraca ich ścieżki.

    Obraz to plansza ``testsrc`` (ruch i podziałka), dźwięk jest ciszą.
    Na klatkach nie ma twarzy, tablic ani tekstu z nagrania — pliki nadają się
    do sprawdzenia pipeline, a nie do pomiaru skuteczności detekcji.
    """
    _check_duration(duration_s)
    _check_fps(fps)
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, width, height in SAMPLE_SIZES:
        destination = output_dir / name
        started = time.perf_counter()
        _render(destination, width, height, duration_s, fps)
        perf_logger.info(
            "perf stage=make_sample seconds=%.6f width=%d height=%d duration_s=%.3f",
            time.perf_counter() - started,
            width,
            height,
            duration_s,
        )
        written.append(destination)
    return written


def _check_duration(duration_s: float) -> None:
    if isinstance(duration_s, bool) or not isinstance(duration_s, (int, float)):
        raise SampleError(_DURATION)
    if not math.isfinite(float(duration_s)) or duration_s <= 0 or duration_s > 30:
        raise SampleError(_DURATION)


def _check_fps(fps: int) -> None:
    if isinstance(fps, bool) or not isinstance(fps, int) or not 1 <= fps <= 60:
        raise SampleError(_FPS)


def _render(destination: Path, width: int, height: int, duration_s: float, fps: int) -> None:
    duration = _format_number(duration_s)
    _ffmpeg(
        [
            "-f",
            "lavfi",
            "-i",
            f"testsrc=size={width}x{height}:rate={fps}:duration={duration}",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r=44100:cl=stereo:d={duration}",
            "-shortest",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            "-b:a",
            "64k",
            str(destination),
        ]
    )


def _format_number(value: float) -> str:
    return format(float(value), ".6f").rstrip("0").rstrip(".")


def _ffmpeg(args: list[str]) -> None:
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise SampleError(_FFMPEG_MISSING)
    command = [executable, "-y", "-hide_banner", "-loglevel", "error", *args]
    flags = _NO_WINDOW if sys.platform == "win32" else 0
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=180,
            creationflags=flags,
        )
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise SampleError(_FFMPEG_FAILED) from exc
    if completed.returncode != 0:
        raise SampleError(_FFMPEG_FAILED)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generuje krótkie próbki 720p i 1080p (H.264, dźwięk ciszy)."
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        default=None,
        help="Katalog wyjściowy (domyślnie data/samples).",
    )
    parser.add_argument(
        "--duration",
        type=float,
        default=3.0,
        help="Długość w sekundach, większa od 0 i nie większa niż 30 (domyślnie 3).",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=25,
        help="Liczba klatek na sekundę, od 1 do 60 (domyślnie 25).",
    )
    args = parser.parse_args(argv)
    output = Path("data/samples") if args.output is None else args.output
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    try:
        written = make_samples(output, duration_s=args.duration, fps=args.fps)
    except SampleError as exc:
        print(exc.message_pl, file=sys.stderr)
        return 1
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
