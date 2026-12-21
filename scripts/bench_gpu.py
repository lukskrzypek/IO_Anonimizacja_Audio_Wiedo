#!/usr/bin/env python3
"""Benchmark GPU/CPU: FPS detekcji, dekodowanie i kodowanie, VRAM, współbieżność z faster-whisper.

    python scripts/bench_gpu.py --samples 1080p 4k --profile gpu --output reports/bench_gpu.json
    python scripts/bench_gpu.py --samples 720p --profile dev          # tylko CPU, bez karty

Co mierzy (punkt kontrolny GPU z tyg. 2, PLAN.md):
1. FPS detekcji twarzy i tablic na próbkach 720p/1080p/4K (w 4K tablice idą kafelkowaniem).
2. Czas dekodowania (CPU, przy CUDA także NVDEC) i transkodowania (libx264, przy CUDA NVENC).
3. Zużycie VRAM (pynvml): globalne zużycie karty ponad stan początkowy, w trakcie pomiaru.
4. Czy detektor i faster-whisper (``small``) mieszczą się razem w VRAM: osobno, sekwencyjnie
   (jeden proces, zwolnienie między modelami) i naraz (dwa procesy).

Bez CUDA albo bez ``pynvml`` skrypt wypisuje komunikat i robi tylko pomiary CPU (VRAM pomija).
Whisper idzie bezpośrednio przez ``faster_whisper`` (bez ``src/audio``). Wynik: JSON oraz tabela
Markdown (data, profil, próbka, metryka, wynik, uwagi) do wklejenia w „Pomiary" w STATUS.md.

Próbki to syntetyczny obraz FFmpeg (bez twarzy), więc FPS opisuje koszt modelu i kafelkowania, a nie
skuteczność. Czas kodowania na takim obrazie jest zaniżony względem prawdziwego materiału.
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import gc
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"
_SCRIPTS = _ROOT / "scripts"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from measure_common import (  # noqa: E402
    emit_actual_profile,
    install_probes,
    make_clip,
    register_nvidia_dlls,
)

_NVIDIA_DLL_DIRS = register_nvidia_dlls()

SAMPLES: dict[str, tuple[int, int]] = {
    "720p": (1280, 720),
    "1080p": (1920, 1080),
    "4k": (3840, 2160),
}
SAMPLE_FPS = 30
WHISPER_SECONDS = 30
VRAM_MARGIN_MB = 256  # zapas na sterownik/pulpit przy ocenie „mieści się"
_TIMEOUT_S = 900


def msg(text: str) -> None:
    print(text, flush=True)


# --- sprzęt ---------------------------------------------------------------------------


class Nvml:
    """Cienka warstwa na ``pynvml``. Gdy biblioteki lub sterownika brak, ``ok`` jest fałszem."""

    def __init__(self) -> None:
        self.ok = False
        self.reason = ""
        self.name = ""
        self.total_mb = 0.0
        self._handle: Any = None
        self._nvml: Any = None
        try:
            import pynvml  # type: ignore[import-not-found,unused-ignore]
        except ImportError:
            self.reason = "brak pakietu pynvml (pip install nvidia-ml-py)"
            return
        try:
            pynvml.nvmlInit()
            self._handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            info = pynvml.nvmlDeviceGetMemoryInfo(self._handle)
            name = pynvml.nvmlDeviceGetName(self._handle)
        except Exception as exc:  # noqa: BLE001 - dowolny błąd NVML oznacza brak karty/sterownika
            self.reason = f"NVML niedostępny ({type(exc).__name__})"
            return
        self._nvml = pynvml
        self.name = name.decode() if isinstance(name, bytes) else str(name)
        self.total_mb = info.total / 1024**2
        self.ok = True

    def used_mb(self) -> float:
        return float(self._nvml.nvmlDeviceGetMemoryInfo(self._handle).used) / 1024**2


class VramMonitor:
    """Próbkuje zużycie VRAM w wątku. Bez NVML nic nie robi, a ``peak_mb`` zostaje ``None``."""

    def __init__(self, nvml: Nvml, interval_s: float = 0.05) -> None:
        self._nvml = nvml
        self._interval = interval_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.baseline_mb: float | None = None
        self.peak_mb: float | None = None

    def __enter__(self) -> VramMonitor:
        if self._nvml.ok:
            self.baseline_mb = self.peak_mb = self._nvml.used_mb()
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join(timeout=2)
            self.peak_mb = max(self.peak_mb or 0.0, self._nvml.used_mb())

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.peak_mb = max(self.peak_mb or 0.0, self._nvml.used_mb())
            time.sleep(self._interval)

    @property
    def delta_mb(self) -> float | None:
        if self.peak_mb is None or self.baseline_mb is None:
            return None
        return self.peak_mb - self.baseline_mb


def cuda_available() -> bool:
    """Prawda tylko gdy sesja ONNX Runtime faktycznie startuje na CUDA (nie sama lista)."""
    try:
        import onnxruntime as ort
    except ImportError:
        return False
    if "CUDAExecutionProvider" not in ort.get_available_providers():
        return False
    model = next((_ROOT / "models").glob("face_detection_yunet*.onnx"), None)
    if model is None:
        return True  # brak modelu do sprawdzenia: ufamy liście dostawców
    try:
        session = ort.InferenceSession(
            str(model), providers=["CUDAExecutionProvider", "CPUExecutionProvider"]
        )
    except Exception:  # noqa: BLE001
        return False
    return session.get_providers()[0] == "CUDAExecutionProvider"


# --- wyniki ---------------------------------------------------------------------------


@dataclasses.dataclass
class Row:
    sample: str
    metric: str
    value: float | None
    unit: str
    notes: str = ""

    def result_text(self) -> str:
        if self.value is None:
            return "n/d"
        return f"{self.value:.1f} {self.unit}".strip()


class Report:
    def __init__(self, profile: str) -> None:
        self.profile = profile
        self.date = dt.date.today().isoformat()
        self.rows: list[Row] = []
        self.meta: dict[str, Any] = {}

    def add(
        self, sample: str, metric: str, value: float | None, unit: str, notes: str = ""
    ) -> None:
        self.rows.append(Row(sample, metric, value, unit, notes))
        msg(f"  {sample:>6} | {metric} | {Row(sample, metric, value, unit).result_text()} {notes}")

    def table(self) -> str:
        lines = [
            "| data | profil | próbka | metryka | wynik | uwagi |",
            "|---|---|---|---|---|---|",
        ]
        for row in self.rows:
            notes = row.notes.replace("|", "/")
            lines.append(
                f"| {self.date} | {self.profile} | {row.sample} | {row.metric} | "
                f"{row.result_text()} | {notes} |"
            )
        return "\n".join(lines)

    def to_json(self) -> dict[str, Any]:
        return {
            "date": self.date,
            "profile": self.profile,
            "meta": self.meta,
            "results": [dataclasses.asdict(row) for row in self.rows],
        }


# --- ffmpeg ---------------------------------------------------------------------------


def _ffmpeg_exe() -> str | None:
    return shutil.which("ffmpeg")


def _ffmpeg_lists(executable: str, flag: str, needle: str) -> bool:
    try:
        done = subprocess.run(
            [executable, "-hide_banner", flag],
            capture_output=True,
            check=False,
            timeout=30,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0 and needle in done.stdout


def make_sample(
    executable: str,
    name: str,
    duration: int,
    workdir: Path,
    source: Path | None = None,
) -> Path:
    width, height = SAMPLES[name]
    path = workdir / f"bench_{name}.mp4"
    if source is not None:
        clip = make_clip(source, 0.0, float(duration), height, workdir)
        return clip
    command = [
        executable, "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi",
        "-i", f"testsrc2=size={width}x{height}:rate={SAMPLE_FPS}:duration={duration}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-pix_fmt", "yuv420p", str(path),
    ]  # fmt: skip
    done = subprocess.run(
        command,
        capture_output=True,
        check=False,
        timeout=_TIMEOUT_S,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if done.returncode != 0:
        raise RuntimeError("Nie udało się wygenerować próbki ffmpeg.")
    return path


def time_ffmpeg(executable: str, args: list[str]) -> float | None:
    command = [executable, "-y", "-hide_banner", "-loglevel", "error", *args, "-f", "null", "-"]
    started = time.perf_counter()
    try:
        done = subprocess.run(
            command,
            capture_output=True,
            check=False,
            timeout=_TIMEOUT_S,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    elapsed = time.perf_counter() - started
    return elapsed if done.returncode == 0 else None


def bench_codec(report: Report, executable: str, sample: Path, name: str, use_gpu: bool) -> None:
    frames = float(_sample_frames(sample, executable))
    decode_cpu = time_ffmpeg(executable, ["-i", str(sample)])
    if decode_cpu:
        report.add(name, "dekodowanie CPU", frames / decode_cpu, "kl./s", "ffmpeg, H.264")
    enc_cpu = time_ffmpeg(executable, ["-i", str(sample), "-c:v", "libx264", "-preset", "veryfast"])
    if enc_cpu:
        report.add(
            name, "transkodowanie CPU (dek.+libx264)", frames / enc_cpu, "kl./s", "preset veryfast"
        )
        if decode_cpu and enc_cpu > decode_cpu:
            report.add(
                name, "≈ samo kodowanie libx264", frames / (enc_cpu - decode_cpu), "kl./s",
                "różnica czasów, przybliżenie",
            )  # fmt: skip
    if not use_gpu:
        return
    if _ffmpeg_lists(executable, "-hwaccels", "cuda"):
        decode_gpu = time_ffmpeg(executable, ["-hwaccel", "cuda", "-i", str(sample)])
        if decode_gpu:
            report.add(name, "dekodowanie NVDEC", frames / decode_gpu, "kl./s", "-hwaccel cuda")
        else:
            report.add(name, "dekodowanie NVDEC", None, "kl./s", "ffmpeg zakończył się błędem")
    else:
        report.add(name, "dekodowanie NVDEC", None, "kl./s", "ffmpeg bez hwaccel cuda")
    if _ffmpeg_lists(executable, "-encoders", "h264_nvenc"):
        enc_gpu = time_ffmpeg(
            executable, ["-i", str(sample), "-c:v", "h264_nvenc", "-preset", "p4"]
        )
        if enc_gpu:
            report.add(
                name, "transkodowanie GPU (dek.+NVENC)", frames / enc_gpu, "kl./s", "h264_nvenc p4"
            )
        else:
            report.add(name, "transkodowanie GPU (dek.+NVENC)", None, "kl./s", "błąd ffmpeg")
    else:
        report.add(name, "transkodowanie GPU (dek.+NVENC)", None, "kl./s", "ffmpeg bez h264_nvenc")


def _sample_frames(sample: Path, executable: str) -> int:
    probe = shutil.which("ffprobe") or str(Path(executable).with_name("ffprobe"))
    try:
        done = subprocess.run(
            [probe, "-v", "error", "-count_frames", "-select_streams", "v:0",
             "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(sample)],
            capture_output=True, check=False, timeout=120,
            text=True, encoding="utf-8", errors="replace",
        )  # fmt: skip
        return int(done.stdout.strip())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0


# --- detekcja -------------------------------------------------------------------------


def _read_frames(sample: Path, count: int) -> list[Any]:
    import cv2

    capture = cv2.VideoCapture(str(sample))
    frames = []
    while len(frames) < count:
        ok, frame = capture.read()
        if not ok:
            break
        frames.append(frame)
    capture.release()
    return frames


def build_detectors(profile_name: str, device: str, plate_model: Path | None) -> dict[str, Any]:
    """Detektory z profilu, ale z urządzeniem narzuconym przez benchmark (CPU gdy brak CUDA)."""
    from core.config import load_profile
    from vision.detectors import DbTextDetector, PlateDetector, YuNetFaceDetector
    from vision.settings import load_vision_settings

    profile = dataclasses.replace(load_profile(profile_name), device=device)
    settings = load_vision_settings(profile_name)
    if plate_model is not None:
        settings = dataclasses.replace(settings, plate_model_path=plate_model)
    return {
        "face": YuNetFaceDetector(settings, profile, profile_name),
        "plate": PlateDetector(settings, profile, profile_name),
        "text": DbTextDetector(settings, profile, profile_name),
    }


def _actual_provider(detector: Any) -> str:
    """Pierwszy provider realnie użyty przez sesję ORT (ORT po cichu wraca na CPU)."""
    try:
        return str(detector._session.get().get_providers()[0])
    except Exception:  # noqa: BLE001 - szukamy dalej (np. PlateDetector / open-image-models)
        pass
    backend = getattr(detector, "_backend", None)
    for holder in (backend, getattr(backend, "detector", None)):
        sess = getattr(holder, "session", None)
        if sess is not None and hasattr(sess, "get_providers"):
            try:
                return str(sess.get_providers()[0])
            except Exception:  # noqa: BLE001
                pass
    settings = getattr(detector, "_settings", None)
    for attr in ("plate_model_path", "face_model_path", "text_model_path"):
        path = getattr(settings, attr, None)
        if path is not None:
            from measure_common import actual_profile_payload

            providers = actual_profile_payload().get("ort", {}).get(Path(path).name)
            if providers:
                return str(providers[0])
    return "nieznany"


def bench_detection(
    report: Report,
    nvml: Nvml,
    sample: Path,
    name: str,
    profile_name: str,
    device: str,
    frames_count: int,
    plate_model: Path | None,
) -> None:
    frames = _read_frames(sample, frames_count)
    if not frames:
        report.add(name, "detekcja", None, "kl./s", "nie odczytano klatek (cv2)")
        return
    detectors = build_detectors(profile_name, device, plate_model)
    labels = (
        ("face", "twarze (YuNet)"),
        ("plate", "tablice (YOLOv9)"),
        ("text", "tekst (PP-OCRv3)"),
    )
    for kind, label in labels:
        detector = detectors[kind]
        if getattr(detector, "is_stub", False):
            report.add(name, f"FPS {label}", None, "kl./s", "brak wag (atrapa); użyj --plate-model")
            continue
        with VramMonitor(nvml) as monitor:  # obejmuje ładowanie modelu, nie tylko inferencję
            for frame in frames[:2]:
                detector.detect(frame, 0)  # rozgrzewka i leniwe ładowanie modelu
            started = time.perf_counter()
            for frame in frames:
                detector.detect(frame, 0)
            elapsed = time.perf_counter() - started
        fps = len(frames) / elapsed
        actual = _actual_provider(detector)
        shown = device
        if device == "cuda" and actual != "CUDAExecutionProvider":
            shown = f"CPU (UWAGA: CUDA zażądana, sesja ORT na {actual}: brak bibliotek CUDA?)"
        extra = f"{shown}, {len(frames)} klatek, {elapsed / len(frames) * 1000:.1f} ms/kl."
        report.add(name, f"FPS {label}", fps, "kl./s", extra)
        if monitor.delta_mb is not None:
            report.add(
                name, f"VRAM {label} (ładowanie + inferencja, szczyt ponad start)",
                monitor.delta_mb, "MB", f"{monitor.peak_mb:.0f} MB łącznie na karcie",
            )  # fmt: skip


# --- VRAM: detektor + whisper ---------------------------------------------------------


def _whisper_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
    except ImportError:
        return False
    return True


def _worker_detector(args: argparse.Namespace) -> dict[str, Any]:
    frames = _read_frames(Path(args.sample), args.frames)
    detectors = build_detectors(
        args.profile, args.device, Path(args.plate_model) if args.plate_model else None
    )
    for detector in detectors.values():
        detector.detect(frames[0], 0)
    return {"loaded": True, "run": lambda: _run_detector(detectors, frames)}


def _run_detector(detectors: dict[str, Any], frames: list[Any]) -> dict[str, Any]:
    started = time.perf_counter()
    for frame in frames:
        for detector in detectors.values():
            detector.detect(frame, 0)
    return {"seconds": time.perf_counter() - started, "frames": len(frames)}


def _whisper_audio() -> Any:
    import numpy as np

    rng = np.random.default_rng(0)
    return (rng.standard_normal(16000 * WHISPER_SECONDS) * 0.05).astype(np.float32)


def _worker_whisper(args: argparse.Namespace) -> dict[str, Any]:
    from faster_whisper import WhisperModel

    compute = getattr(args, "compute_type", None) or (
        "float16" if args.device == "cuda" else "int8"
    )
    model = WhisperModel(args.whisper_model, device=args.device, compute_type=compute)
    audio = _whisper_audio()

    def run() -> dict[str, Any]:
        started = time.perf_counter()
        segments, _info = model.transcribe(audio, beam_size=1, language="pl")
        count = sum(1 for _ in segments)  # wymusza dekodowanie; treść nie jest zapisywana
        return {"seconds": time.perf_counter() - started, "segments": count}

    return {"loaded": True, "run": run}


def worker_main(args: argparse.Namespace) -> int:
    """Proces roboczy: ładuje modele, melduje READY, czeka na GO, mierzy, drukuje RESULT."""
    if args.worker == "sequential":
        det = _worker_detector(args)
        out_det = det["run"]()
        del det
        gc.collect()
        wh = _worker_whisper(args)
        out_wh = wh["run"]()
        print("RESULT " + json.dumps({"detector": out_det, "whisper": out_wh}), flush=True)
        return 0
    loader = _worker_detector if args.worker == "detector" else _worker_whisper
    state = loader(args)
    print("READY", flush=True)
    if args.wait_go:
        sys.stdin.readline()
    print("RESULT " + json.dumps(state["run"]()), flush=True)
    return 0


class Worker:
    def __init__(self, kind: str, common: list[str], wait_go: bool) -> None:
        command = [sys.executable, str(Path(__file__).resolve()), "--worker", kind, *common]
        if wait_go:
            command.append("--wait-go")
        self.kind = kind
        self.lines: queue.Queue[str] = queue.Queue()
        self.proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf-8", errors="replace", cwd=_ROOT,
        )  # fmt: skip
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        assert self.proc.stdout is not None
        for line in self.proc.stdout:
            if line.startswith("ACTUAL_PROFILE "):
                # przekazujemy dowód profilu procesu roboczego do orkiestratora
                print(line.strip(), flush=True)
                continue
            self.lines.put(line.strip())
        self.lines.put("EOF")

    def wait_for(self, prefix: str, timeout: float = _TIMEOUT_S) -> str | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                line = self.lines.get(timeout=1)
            except queue.Empty:
                continue
            if line.startswith(prefix):
                return line[len(prefix) :].strip()
            if line == "EOF":
                return None
        return None

    def go(self) -> None:
        assert self.proc.stdin is not None
        try:
            self.proc.stdin.write("GO\n")
            self.proc.stdin.flush()
        except OSError:
            pass

    def close(self) -> None:
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            self.proc.kill()


def _fits(peak_mb: float, total_mb: float) -> bool:
    return peak_mb <= total_mb - VRAM_MARGIN_MB


def bench_vram_scenarios(
    report: Report, nvml: Nvml, common: list[str], sample_name: str, scenario: str = "all"
) -> None:
    if not nvml.ok:
        msg(f"  Pomiar VRAM pominięty: {nvml.reason}.")
        return
    if not _whisper_available():
        msg("  Scenariusze VRAM z whisperem pominięte: brak pakietu faster-whisper.")
        return
    total = nvml.total_mb
    note_total = f"karta {nvml.name}, {total:.0f} MB"

    def single(kind: str, label: str) -> None:
        with VramMonitor(nvml) as monitor:
            worker = Worker(kind, common, wait_go=False)
            result = worker.wait_for("RESULT")
            worker.close()
        report_scenario(label, monitor, result is not None)

    def report_scenario(label: str, monitor: VramMonitor, ok: bool) -> None:
        if not ok or monitor.peak_mb is None or monitor.delta_mb is None:
            report.add(
                sample_name, f"VRAM {label}", None, "MB", "proces roboczy zakończył się błędem"
            )
            return
        verdict = "mieści się" if _fits(monitor.peak_mb, total) else "NIE MIEŚCI SIĘ"
        report.add(
            sample_name, f"VRAM {label} (szczyt ponad start)", monitor.delta_mb, "MB",
            f"{verdict}; szczyt na karcie {monitor.peak_mb:.0f} MB; {note_total}",
        )  # fmt: skip

    if scenario == "all":
        single("detector", "detektor osobno")
        single("whisper", "whisper osobno")
    if scenario in {"all", "sequential"}:
        single("sequential", "sekwencyjnie (jeden proces)")
    if scenario == "sequential":
        return
    with VramMonitor(nvml) as monitor:
        workers = [Worker("detector", common, True), Worker("whisper", common, True)]
        ready = [w.wait_for("READY") is not None for w in workers]
        results: list[str | None] = [None, None]
        if all(ready):
            for worker in workers:
                worker.go()
            results = [w.wait_for("RESULT") for w in workers]
        else:  # któryś proces nie załadował modelu: nie czekamy na drugi
            for worker in workers:
                worker.proc.kill()
        for worker in workers:
            worker.close()
    report_scenario("naraz (dwa procesy)", monitor, all(r is not None for r in results))


# --- główny przebieg ------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark GPU/CPU (detekcja, kodek, VRAM, whisper)."
    )
    parser.add_argument("--profile", default=os.environ.get("APP_PROFILE", "dev"))
    parser.add_argument("--samples", nargs="+", default=["1080p", "4k"], choices=sorted(SAMPLES))
    parser.add_argument("--duration", type=int, default=3, help="Długość próbek (s).")
    parser.add_argument("--frames", type=int, default=20, help="Klatek do pomiaru detekcji.")
    parser.add_argument(
        "--plate-model", type=Path, help="ONNX tablic do pomiaru (np. yolox_s.onnx)."
    )
    parser.add_argument("--whisper-model", default="small")
    parser.add_argument("--no-whisper", action="store_true", help="Pomiń scenariusze whisper/VRAM.")
    parser.add_argument("--output", type=Path, default=Path("reports/bench_gpu.json"))
    parser.add_argument("--workdir", type=Path, help="Katalog próbek (domyślnie tymczasowy).")
    parser.add_argument("--input", type=Path, help="Nagranie źródłowe zamiast testsrc2.")
    parser.add_argument(
        "--clip-seconds", type=int, default=None, help="Długość fragmentu z --input (s)."
    )
    parser.add_argument("--codec-only", action="store_true", help="Tylko NVDEC/NVENC i CPU kodek.")
    parser.add_argument("--vram-only", action="store_true", help="Tylko scenariusze VRAM.")
    parser.add_argument(
        "--scenario",
        choices=["all", "parallel", "sequential"],
        default="all",
        help="Scenariusze VRAM: wszystkie, tylko dwa procesy naraz albo tylko sekwencyjnie.",
    )
    parser.add_argument(
        "--force-cpu",
        action="store_true",
        help="Te same modele co profil, ale wymuszone CPU (punkt odniesienia dla GPU).",
    )
    parser.add_argument(
        "--compute-type",
        default=None,
        help="compute_type Whispera (np. int8_float16). Domyślnie float16/int8 wg urządzenia.",
    )
    parser.add_argument(
        "--worker", choices=["detector", "whisper", "sequential"], help=argparse.SUPPRESS
    )
    parser.add_argument("--wait-go", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--sample", help=argparse.SUPPRESS)
    parser.add_argument("--device", default="cpu", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    install_probes()
    emit_actual_profile("cpu" if args.force_cpu else args.profile)
    if args.duration <= 0 or args.frames <= 0:
        print("--duration i --frames muszą być dodatnie.", file=sys.stderr)
        return 1
    if args.clip_seconds is not None and args.clip_seconds <= 0:
        print("--clip-seconds musi być dodatnie.", file=sys.stderr)
        return 1
    if args.worker:
        return worker_main(args)

    executable = _ffmpeg_exe()
    if executable is None:
        print(
            "Nie znaleziono ffmpeg na PATH. Zainstaluj FFmpeg i dodaj go do PATH.", file=sys.stderr
        )
        return 1
    nvml = Nvml()
    cuda = cuda_available()
    wants_gpu = args.profile == "gpu"
    # profil dev zawsze mierzy CPU (punkt odniesienia); --force-cpu robi to samo dla modeli gpu
    use_gpu = cuda and nvml.ok and wants_gpu and not args.force_cpu
    if wants_gpu and not use_gpu and not args.force_cpu:
        msg("UWAGA: profil gpu, ale brak działającego CUDA/NVML. Wykonuję tylko pomiary CPU.")
    if not cuda:
        msg("Brak CUDAExecutionProvider w ONNX Runtime: detekcja na CPU, NVDEC/NVENC pominięte.")
    if not nvml.ok:
        msg(f"Brak pomiaru VRAM: {nvml.reason}.")
    device = "cuda" if use_gpu else "cpu"
    label = args.profile if (use_gpu or not wants_gpu) else f"{args.profile} (tylko CPU)"
    if args.force_cpu:
        label = f"{args.profile} (CPU wymuszone)"
    report = Report(label)
    report.meta = {
        "device": device,
        "cuda_provider": cuda,
        "nvml": nvml.ok,
        "gpu": nvml.name or None,
        "total_vram_mb": round(nvml.total_mb) if nvml.ok else None,
        "python": sys.version.split()[0],
        "plate_model": str(args.plate_model) if args.plate_model else None,
        "whisper_model": args.whisper_model,
        "compute_type": args.compute_type,
        "input": args.input.name if args.input else None,
        "codec_only": args.codec_only,
        "vram_only": args.vram_only,
    }

    clip_seconds = args.clip_seconds if args.clip_seconds is not None else args.duration
    source = args.input
    if source is not None and not source.is_file():
        print(f"Brak pliku wejściowego: {source.name}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="bench-") as tmp:
        workdir = args.workdir or Path(tmp)
        workdir.mkdir(parents=True, exist_ok=True)
        samples: dict[str, Path] = {}
        for name in args.samples:
            msg(f"Próbka {name}:")
            samples[name] = make_sample(executable, name, clip_seconds, workdir, source=source)
            if not args.vram_only:
                bench_codec(report, executable, samples[name], name, use_gpu)
            if not args.codec_only and not args.vram_only:
                bench_detection(
                    report,
                    nvml,
                    samples[name],
                    name,
                    args.profile,
                    device,
                    args.frames,
                    args.plate_model,
                )
        want_vram = (args.vram_only or not args.codec_only) and not args.no_whisper
        if want_vram and samples:
            biggest = max(samples, key=lambda n: SAMPLES[n][0])
            msg(f"Scenariusze VRAM (detektor + whisper {args.whisper_model}), próbka {biggest}:")
            common = [
                "--profile", args.profile, "--device", device, "--sample", str(samples[biggest]),
                "--frames", str(args.frames), "--whisper-model", args.whisper_model,
            ]  # fmt: skip
            if args.compute_type:
                common += ["--compute-type", args.compute_type]
            if args.plate_model:
                common += ["--plate-model", str(args.plate_model)]
            bench_vram_scenarios(report, nvml, common, biggest, args.scenario)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report.to_json(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    msg("\nTabela do STATUS.md (sekcja Pomiary):\n")
    msg(report.table())
    msg(f"\nZapisano: {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
