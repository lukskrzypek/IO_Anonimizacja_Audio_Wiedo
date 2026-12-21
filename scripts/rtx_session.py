#!/usr/bin/env python3
"""Orkiestrator sesji pomiarowej na RTX 3060 Ti (PLAN_TYDZIEN5.md sekcja 3, etapy E0–E9).

Wywołuje istniejące skrypty w podprocesach. Nie powiela logiki pipeline ani detektorów.

    python scripts/rtx_session.py --dry-run
    python scripts/rtx_session.py --quick
    python scripts/rtx_session.py --only E0,E1
    python scripts/rtx_session.py E3 --force
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = _ROOT / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from measure_common import register_nvidia_dlls  # noqa: E402

PYTHON = sys.executable
STAGE_IDS = tuple(f"E{i}" for i in range(10))
STAGE_NAMES = {
    "E0": "preflight",
    "E1": "bench_gpu",
    "E2": "NVDEC i NVENC",
    "E3": "pipeline",
    "E4": "VRAM razem",
    "E5": "kafelki",
    "E6": "pelne ewaluacje",
    "E7": "WER FLEURS",
    "E8": "pelne nagrania",
    "E9": "SCRFD-10G",
}
THRESHOLDS = "0.05,0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8"
MIN_FREE_GB = 10.0
VRAM_DELTA_MB = 30.0
GPU_UTIL_MIN = 5.0
E1_MIN_SPEEDUP = 2.0  # GPU wolniejszy niż 2x CPU = alarm
E3_GPU_UTIL_BOUND = 40.0  # % ; poniżej (przy CPU > E3_CPU_BOUND) etap ograniczony przez CPU
E3_CPU_BOUND = 80.0  # %
E3_ESTIMATES_S = (138.0, 1800.0)  # szacunek dla nagrania 138 s i 30 min
E4_WHISPER_MODELS = ("small", "medium", "large-v3")
E4_VRAM_LIMIT_MB = 8192.0
E7_WER_TARGET = 0.10  # wymaganie: WER <= 10%
E9_BUDGET_MS_1080P = 100.0  # docs/decyzje.md, plan eksperymentu pkt 7: twarze 1080p <= 100 ms
SCRFD_ENV = "SCRFD_ONNX"
SCRFD_FILE = "det_10g.onnx"
SCRFD_LICENSE = "wagi tylko do badań niekomercyjnych (insightface); kod MIT"
SCRFD_SOURCE = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip"
SCRFD_HOWTO = (
    f"Wypakuj {SCRFD_FILE} z buffalo_l.zip (v0.7 insightface) do katalogu POZA repo, sprawdź "
    f"SHA-256 z docs/decyzje.md i ustaw zmienną {SCRFD_ENV} na ten plik."
)
E7_MODELS = ("base", "small", "medium", "large-v3")
DOWNLOAD_GPU = "python scripts/download_models.py --profile gpu"

Runner = Callable[..., "RunOutcome"]


@dataclass
class Step:
    name: str
    argv: list[str]
    argv_quick: list[str] | None = None
    profil_zadany: str = "gpu"
    wymaga_profilu_gpu: bool = True
    optional: bool = False
    skip_reason: str | None = None
    artifacts: list[str] = field(default_factory=list)
    kind: str = "subprocess"  # subprocess | builtin
    builtin: str | None = None
    requires: list[str] = field(default_factory=list)  # kroki, które muszą być `ok` przed tym


@dataclass
class Stage:
    id: str
    nazwa: str
    kroki: list[Step]
    wejscia: list[Path]
    wymaga_cuda: bool = True
    opt_in: bool = False  # domyślnie wyłączony: tylko przez `--only` albo `rtx_session.py E9`


@dataclass
class RunOutcome:
    returncode: int
    stdout: str
    stderr: str
    seconds: float
    samples: list[dict[str, float]]
    extra: dict[str, Any] = field(default_factory=dict)  # dopisywane do rekordu kroku


def script(name: str) -> str:
    return str(_SCRIPTS / name)


def write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Zapis JSON UTF-8/LF: plik tymczasowy, fsync, ``os.replace``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    data = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except Exception:
        if tmp.exists():
            tmp.unlink()
        raise


def _merge_profiles(payloads: list[dict[str, Any]]) -> dict[str, Any]:
    """Łączy linie ACTUAL_PROFILE rodzica i procesów roboczych (bez linii „brak")."""
    useful = [p for p in payloads if p.get("urzadzenie") != "brak"]
    if not useful:
        return payloads[-1]
    if len(useful) == 1:
        return useful[0]
    merged = dict(useful[-1])
    ort: dict[str, Any] = {}
    ct2: dict[str, Any] = {}
    for payload in useful:
        ort.update(payload.get("ort") or {})
        for key, value in (payload.get("ctranslate2") or {}).items():
            if value is not None:
                ct2[key] = value
    devices: set[str] = set()
    for name, providers in ort.items():
        if name.lower().startswith("silero_vad"):
            continue
        if providers:
            devices.add("cuda" if providers[0] == "CUDAExecutionProvider" else "cpu")
    if ct2.get("device"):
        devices.add("cuda" if ct2["device"] == "cuda" else "cpu")
    merged["ort"] = ort
    merged["ctranslate2"] = ct2
    merged["urzadzenie"] = (
        next(iter(devices)) if len(devices) == 1 else ("mieszane" if devices else "brak")
    )
    return merged


def parse_actual_profile(text: str) -> dict[str, Any] | None:
    found: list[dict[str, Any]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("ACTUAL_PROFILE "):
            continue
        raw = stripped[len("ACTUAL_PROFILE ") :]
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            found.append(payload)
    if not found:
        return None
    return _merge_profiles(found)


def _stats(values: list[float]) -> tuple[float | None, float | None]:
    if not values:
        return None, None
    return round(statistics.fmean(values), 1), round(max(values), 1)


def summarize_samples(samples: list[dict[str, float]]) -> dict[str, Any]:
    vrams = [s["vram_mb"] for s in samples if "vram_mb" in s]
    utils = [s["gpu_util"] for s in samples if "gpu_util" in s]
    cpus = [s["cpu"] for s in samples if "cpu" in s]
    baseline = vrams[0] if vrams else None
    peak = max(vrams) if vrams else None
    delta = None if baseline is None or peak is None else peak - baseline
    util_mean, util_max = _stats(utils)
    cpu_mean, cpu_max = _stats(cpus)
    vram_mean, _ = _stats(vrams)
    return {
        "liczba_probek": len(samples),
        "vram_przyrost_mb": None if delta is None else round(delta, 1),
        "vram_start_mb": None if baseline is None else round(baseline, 1),
        "vram_srednia_mb": vram_mean,
        "gpu_util_srednia": util_mean,
        "gpu_util_max": util_max,
        "cpu_srednia": cpu_mean,
        "cpu_max": cpu_max,
        "vram_szczyt_mb": None if peak is None else round(peak, 1),
    }


def cross_check(actual: dict[str, Any] | None, samples_summary: dict[str, Any]) -> str:
    if actual is None:
        return "niezgodne"
    device = actual.get("urzadzenie")
    delta = samples_summary.get("vram_przyrost_mb")
    util = samples_summary.get("gpu_util_max")
    gpu_busy = (delta is not None and delta >= VRAM_DELTA_MB) or (
        util is not None and util >= GPU_UTIL_MIN
    )
    if device == "cuda":
        if delta is None and util is None:
            return "niezgodne"
        return "zgodne" if gpu_busy else "niezgodne"
    if device in {"cpu", "brak"}:
        return "zgodne"
    return "niezgodne"


def decide_profile(
    requested: str,
    actual: dict[str, Any] | None,
    check: str,
) -> tuple[str, list[str]]:
    """Zwraca (profil_faktyczny, ostrzezenia). Nigdy nie zwraca gpu bez obu dowodów."""
    warnings: list[str] = []
    if requested in {"n/d", "nd"}:
        return "n/d", warnings
    if actual is None:
        warnings.append("brak linii ACTUAL_PROFILE")
        return "nieznany", warnings
    device = actual.get("urzadzenie")
    if requested == "gpu":
        if device != "cuda":
            warnings.append(f"zadano gpu, proces zgłosił urządzenie {device}")
            return ("cpu" if device == "cpu" else "nieznany"), warnings
        if check != "zgodne":
            warnings.append("kontrola krzyżowa nvidia-smi niezgodna z ACTUAL_PROFILE")
            return "nieznany", warnings
        return "gpu", warnings
    if requested in {"dev", "cpu"}:
        if device == "cpu":
            return requested, warnings
        warnings.append(f"zadano dev, proces zgłosił urządzenie {device}")
        return "nieznany", warnings
    warnings.append(f"nieznany profil zadany {requested}")
    return "nieznany", warnings


def parse_nvidia_smi(text: str) -> dict[str, Any]:
    """Parsuje zwykłe wyjście ``nvidia-smi`` (sterownik, CUDA, model, VRAM)."""
    info: dict[str, Any] = {
        "sterownik": None,
        "cuda": None,
        "model": None,
        "vram_mb": None,
        "surowe_ok": False,
    }
    for line in text.splitlines():
        if "Driver Version:" in line and "CUDA Version:" in line:
            parts = line.replace("|", " ").split()
            if "Version:" in parts:
                try:
                    info["sterownik"] = parts[parts.index("Version:") + 1]
                except (ValueError, IndexError):
                    pass
            if "CUDA" in line:
                try:
                    cuda_idx = parts.index("CUDA")
                    info["cuda"] = parts[cuda_idx + 2]
                except (ValueError, IndexError):
                    pass
            info["surowe_ok"] = True
        if "NVIDIA" in line and (
            "GeForce" in line or "RTX" in line or "Quadro" in line or "Tesla" in line
        ):
            chunk = line
            for token in ("NVIDIA", "GeForce", "RTX", "Quadro", "Tesla"):
                if token in chunk:
                    start = chunk.find("NVIDIA")
                    rest = chunk[start:]
                    name = rest.split("  ")[0].split("|")[0].strip()
                    info["model"] = name
                    break
        match = re.search(r"(\d+)\s*MiB\s*/\s*(\d+)\s*MiB", line)
        if match:
            info["vram_mb"] = int(match.group(2))
    return info


def parse_ffmpeg_version(text: str) -> str | None:
    for line in text.splitlines():
        if line.lower().startswith("ffmpeg version"):
            return line.strip()
    return None


def git_info(root: Path) -> tuple[str, bool]:
    commit = "nieznany"
    try:
        done = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            cwd=root,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        commit = done.stdout.strip() or "nieznany"
    except OSError:
        return commit, False
    try:
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            cwd=root,
            check=False,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        return commit, False
    dirty = False
    for line in status.stdout.splitlines():
        path = line[3:].strip().replace("\\", "/")
        if path.startswith("docs/pomiary/") or path == "docs/pomiary":
            continue
        if path:
            dirty = True
            break
    return commit, not dirty


def package_version(dist: str) -> str | None:
    try:
        from importlib.metadata import version

        return version(dist)
    except Exception:  # noqa: BLE001
        return None


def collect_versions() -> dict[str, str | None]:
    ffmpeg = shutil.which("ffmpeg")
    ffmpeg_ver = None
    if ffmpeg:
        try:
            done = subprocess.run(
                [ffmpeg, "-version"],
                capture_output=True,
                check=False,
                timeout=20,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            ffmpeg_ver = parse_ffmpeg_version(done.stdout or done.stderr)
        except (OSError, subprocess.TimeoutExpired):
            ffmpeg_ver = None
    return {
        "ffmpeg": ffmpeg_ver,
        "onnxruntime": package_version("onnxruntime-gpu") or package_version("onnxruntime"),
        "ctranslate2": package_version("ctranslate2"),
        "faster-whisper": package_version("faster-whisper"),
        "python": sys.version.split()[0],
    }


def nvidia_smi_text() -> str:
    exe = shutil.which("nvidia-smi")
    if exe is None:
        return ""
    try:
        done = subprocess.run(
            [exe],
            capture_output=True,
            check=False,
            timeout=20,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return done.stdout or ""


def ensure_pip_freeze(out_dir: Path) -> dict[str, str]:
    path = out_dir / "pip_freeze.txt"
    if not path.is_file():
        try:
            done = subprocess.run(
                [PYTHON, "-m", "pip", "freeze"],
                capture_output=True,
                check=False,
                timeout=60,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            text = done.stdout if done.returncode == 0 else ""
        except (OSError, subprocess.TimeoutExpired):
            text = ""
        path.write_text(text, encoding="utf-8", newline="\n")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"plik": path.name, "sha256": digest}


def child_env(argv: list[str]) -> dict[str, str]:
    register_nvidia_dlls()
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    if len(argv) > 1 and Path(argv[1]).name in {"doctor.py", "rtx_preflight.py"}:
        env["APP_PROFILE"] = "gpu"
        env["RTX_SESSION"] = "1"
    else:
        env.setdefault("APP_PROFILE", "gpu")
    return env


def _cpu_times() -> tuple[float, float] | None:
    """(czas bezczynny, czas łączny) systemu; Windows przez ctypes, Linux przez /proc/stat."""
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes

            idle = wintypes.FILETIME()
            kernel = wintypes.FILETIME()
            user = wintypes.FILETIME()
            ok = ctypes.windll.kernel32.GetSystemTimes(  # type: ignore[attr-defined,unused-ignore]
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
            )
            if not ok:
                return None

            def value(ft: Any) -> float:
                return float((ft.dwHighDateTime << 32) | ft.dwLowDateTime)

            # kernel zawiera czas bezczynny
            return value(idle), value(kernel) + value(user)
        except Exception:  # noqa: BLE001
            return None
    try:
        first = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0].split()[1:]
        numbers = [float(x) for x in first]
        return numbers[3] + (numbers[4] if len(numbers) > 4 else 0.0), sum(numbers)
    except (OSError, ValueError, IndexError):
        return None


class CpuMeter:
    """Użycie CPU (%) między kolejnymi odczytami; bez zewnętrznych zależności."""

    def __init__(self, reader: Callable[[], tuple[float, float] | None] = _cpu_times) -> None:
        self._reader = reader
        self._prev = reader()

    def read(self) -> float | None:
        now = self._reader()
        prev, self._prev = self._prev, now
        if prev is None or now is None:
            return None
        total = now[1] - prev[1]
        if total <= 0:
            return None
        busy = (total - (now[0] - prev[0])) / total * 100.0
        return max(0.0, min(100.0, busy))


def _read_gpu_sample() -> dict[str, float]:
    exe = shutil.which("nvidia-smi")
    sample: dict[str, float] = {}
    if exe is None:
        return sample
    try:
        done = subprocess.run(
            [
                exe,
                "--query-gpu=utilization.gpu,memory.used",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            check=False,
            timeout=5,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return sample
    line = (done.stdout or "").strip().splitlines()
    if not line:
        return sample
    parts = [p.strip() for p in line[0].split(",")]
    try:
        sample["gpu_util"] = float(parts[0])
        sample["vram_mb"] = float(parts[1])
    except (IndexError, ValueError):
        return {}
    return sample


class Sampler:
    """Co ``interval_s`` próbkuje nvidia-smi (GPU-Util, VRAM) i CPU (niezależnie od GPU)."""

    def __init__(self, interval_s: float = 1.0) -> None:
        self.interval_s = interval_s
        self.samples: list[dict[str, float]] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._cpu = CpuMeter()

    def _take(self, with_cpu: bool = True) -> dict[str, float]:
        sample = _read_gpu_sample()
        cpu = self._cpu.read() if with_cpu else None
        if cpu is not None:
            sample["cpu"] = cpu
        return sample

    def start(self) -> None:
        first = self._take(with_cpu=False)
        if first:
            self.samples.append(first)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> list[dict[str, float]]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        last = self._take()
        if last:
            self.samples.append(last)
        return self.samples

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_s):
            sample = self._take()
            if sample:
                self.samples.append(sample)


def run_subprocess(argv: list[str], log_path: Path, timeout: float | None = None) -> RunOutcome:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    sampler = Sampler()
    sampler.start()
    try:
        proc = subprocess.Popen(
            argv,
            cwd=_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=child_env(argv),
        )
    except OSError as exc:
        sampler.stop()
        return RunOutcome(1, "", str(exc), time.perf_counter() - started, [])
    chunks: list[str] = []
    assert proc.stdout is not None
    # log rośnie na bieżąco: postęp długich kroków (E6) widać w trakcie, nie dopiero po końcu
    with log_path.open("w", encoding="utf-8", newline="\n") as log:
        try:
            for line in proc.stdout:
                chunks.append(line)
                log.write(line)
                log.flush()
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            returncode = 1
            chunks.append("Przekroczono limit czasu.\n")
            log.write("Przekroczono limit czasu.\n")
    samples = sampler.stop()
    text = "".join(chunks)
    return RunOutcome(returncode, text, "", time.perf_counter() - started, samples)


def default_paths() -> dict[str, Path]:
    public = _ROOT / "data" / "samples" / "public"
    return {
        "video1": _ROOT / "data" / "samples" / "video1.mp4",
        "video2": _ROOT / "data" / "samples" / "video2.mp4",
        "pp4av": public / "converted" / "pp4av" / "index.json",
        "wider": public / "converted" / "wider_face_val" / "index.json",
        "textocr": public / "converted" / "textocr" / "index.json",
        "fleurs": public / "fleurs",
        "models": _ROOT / "models",
        "yunet": _ROOT / "models" / "face_detection_yunet_2023mar.onnx",
        "plates": _ROOT / "models" / "yolo-v9-s-608-license-plates-end2end.onnx",
        "text": _ROOT / "models" / "text_detection_en_ppocrv3_2023may.onnx",
    }


def _ffmpeg_has(flag: str, needle: str) -> bool:
    exe = shutil.which("ffmpeg")
    if exe is None:
        return False
    try:
        done = subprocess.run(
            [exe, "-hide_banner", flag],
            capture_output=True,
            check=False,
            timeout=30,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    blob = (done.stdout or "") + (done.stderr or "")
    return needle in blob


def builtin_e0_nvidia(_step: Step, _ctx: dict[str, Any]) -> RunOutcome:
    started = time.perf_counter()
    text = nvidia_smi_text()
    info = parse_nvidia_smi(text)
    ok = bool(text) and info.get("model")
    payload = json.dumps(info, ensure_ascii=False)
    code = 0 if ok else 1
    msg = payload if ok else "nvidia-smi niedostępne albo brak karty NVIDIA."
    return RunOutcome(code, msg + "\n", "", time.perf_counter() - started, [])


def builtin_e0_ffmpeg(_step: Step, _ctx: dict[str, Any]) -> RunOutcome:
    started = time.perf_counter()
    enc = _ffmpeg_has("-encoders", "h264_nvenc")
    dec = _ffmpeg_has("-decoders", "h264_cuvid")
    if enc and dec:
        return RunOutcome(
            0, "h264_nvenc i h264_cuvid: obecne\n", "", time.perf_counter() - started, []
        )
    missing = []
    if not enc:
        missing.append("h264_nvenc")
    if not dec:
        missing.append("h264_cuvid")
    msg = (
        "ffmpeg bez " + ", ".join(missing) + ".\n"
        "napraw: zainstaluj FFmpeg z NVENC/NVDEC (pełna kompilacja) i dodaj do PATH.\n"
    )
    return RunOutcome(1, msg, "", time.perf_counter() - started, [])


def builtin_e0_disk(_step: Step, ctx: dict[str, Any]) -> RunOutcome:
    started = time.perf_counter()
    out_dir: Path = ctx["out_dir"]
    workdir: Path = ctx["workdir"]
    lines = []
    ok = True
    for label, path in (("out-dir", out_dir), ("workdir", workdir)):
        path.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(path)
        free_gb = usage.free / 1024**3
        lines.append(f"{label}: wolne {free_gb:.1f} GB")
        if free_gb < MIN_FREE_GB:
            ok = False
    if not ok:
        lines.append(f"Za mało miejsca (wymagane ≥ {MIN_FREE_GB:.0f} GB).")
    return RunOutcome(
        0 if ok else 1, "\n".join(lines) + "\n", "", time.perf_counter() - started, []
    )


def builtin_e0_assets(_step: Step, _ctx: dict[str, Any]) -> RunOutcome:
    from download_models import WHISPER_REPOS
    from eval_wer_fleurs import fleurs_checked_paths_text, fleurs_exists

    started = time.perf_counter()
    paths = default_paths()
    repairs = {
        paths["video2"]: 'Copy-Item -LiteralPath "<plik od prowadzącego>" '
        '-Destination "data/samples/video2.mp4"',
        **{paths[key]: DOWNLOAD_GPU for key in ("yunet", "plates", "text")},
    }
    for key, folder in (("pp4av", "pp4av"), ("wider", "wider_face"), ("textocr", "textocr")):
        index = paths[key]
        repairs[index] = (
            f"python scripts/import_public_dataset.py --dataset {index.parent.name} "
            f"data/samples/public/{folder}"
        )
    for size in E7_MODELS:
        repo, revision = WHISPER_REPOS[size]
        cache = paths["models"] / f"models--{repo.replace('/', '--')}"
        extra = "" if size == "small" else f" --whisper-extra {size}"
        repairs[cache / "snapshots" / revision / "model.bin"] = DOWNLOAD_GPU + extra
    missing = [
        f"Brak: {path}\nnapraw: {fix}\n" for path, fix in repairs.items() if not path.is_file()
    ]
    for lang in ("pl_pl", "en_us"):
        if not fleurs_exists(paths["fleurs"], lang):
            checked = fleurs_checked_paths_text(paths["fleurs"], lang)
            missing.append(f"Brak: {checked}\nnapraw: python scripts/download_fleurs.py --yes\n")
    if missing:
        return RunOutcome(1, "".join(missing), "", time.perf_counter() - started, [])
    return RunOutcome(0, "zbiory i modele: obecne\n", "", time.perf_counter() - started, [])


def scrfd_expected_sha(decyzje: Path | None = None) -> str | None:
    """SHA-256 `det_10g.onnx` z tabeli wag w docs/decyzje.md (jedyne źródło prawdy)."""
    path = decyzje or (_ROOT / "docs" / "decyzje.md")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    for line in text.splitlines():
        if SCRFD_FILE in line and "SHA-256" not in line.split("|")[0]:
            match = re.search(r"`([0-9a-f]{64})`", line)
            if match:
                return match.group(1)
    return None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cuda_env_problem() -> str | None:
    """Opis braku środowiska CUDA dla ORT i nvidia-smi albo ``None``, gdy jest w porządku."""
    register_nvidia_dlls()
    try:
        import onnxruntime as ort
    except ImportError:
        return "brak pakietu onnxruntime"
    if "CUDAExecutionProvider" not in ort.get_available_providers():
        return "onnxruntime bez CUDAExecutionProvider (zainstalowano wersję CPU?)"
    if shutil.which("nvidia-smi") is None:
        return "brak nvidia-smi (pomiar VRAM niemożliwy)"
    try:
        import cv2  # noqa: F401
    except ImportError:
        return "brak pakietu opencv (cv2)"
    return None


def builtin_e9_wagi(_step: Step, _ctx: dict[str, Any]) -> RunOutcome:
    """Wagi SCRFD-10G: poza repo, SHA-256 zgodny z docs/decyzje.md, licencja zapisana w wyniku."""
    started = time.perf_counter()

    def fail(text: str) -> RunOutcome:
        return RunOutcome(1, text.rstrip() + "\n", "", time.perf_counter() - started, [])

    raw = os.environ.get(SCRFD_ENV)
    if not raw:
        return fail(
            f"E9: brak wag SCRFD-10G (zmienna {SCRFD_ENV} nie jest ustawiona).\n{SCRFD_HOWTO}"
        )
    weights = Path(raw)
    if not weights.is_file():
        return fail(f"E9: plik wag z {SCRFD_ENV} nie istnieje: {weights.name}.\n{SCRFD_HOWTO}")
    resolved = weights.resolve()
    if resolved == _ROOT.resolve() or _ROOT.resolve() in resolved.parents:
        return fail(
            "E9: wagi SCRFD leżą w repozytorium. Licencja (tylko badania niekomercyjne) wymaga "
            f"trzymania ich poza repo.\n{SCRFD_HOWTO}"
        )
    expected = scrfd_expected_sha()
    if expected is None:
        return fail(f"E9: w docs/decyzje.md nie znaleziono SHA-256 pliku {SCRFD_FILE}.")
    actual = sha256_file(weights)
    if actual != expected:
        return fail(
            f"E9: SHA-256 wag nie zgadza się z docs/decyzje.md (oczekiwano {expected}, "
            f"jest {actual}). To nie jest zatwierdzony plik {SCRFD_FILE}.\n{SCRFD_HOWTO}"
        )
    problem = cuda_env_problem()
    if problem is not None:
        return fail(f"E9: środowisko nie nadaje się do pomiaru na GPU: {problem}.")
    info = {
        "plik": weights.name,
        "sha256": actual,
        "rozmiar_b": weights.stat().st_size,
        "zrodlo": SCRFD_SOURCE,
        "licencja": SCRFD_LICENSE,
        "poza_repo": True,
    }
    text = "E9: wagi SCRFD-10G zweryfikowane. " + json.dumps(info, ensure_ascii=False)
    return RunOutcome(0, text + "\n", "", time.perf_counter() - started, [], extra={"wagi": info})


BUILTINS: dict[str, Callable[[Step, dict[str, Any]], RunOutcome]] = {
    "e9_wagi": builtin_e9_wagi,
    "e0_nvidia": builtin_e0_nvidia,
    "e0_ffmpeg": builtin_e0_ffmpeg,
    "e0_disk": builtin_e0_disk,
    "e0_assets": builtin_e0_assets,
}


def e7_eval_argv(
    py: str,
    fleurs_dir: Path,
    lang: str,
    model: str,
    dest: Path,
    *,
    quick: bool,
) -> list[str]:
    """Buduje listę argumentów dla każdego kroku ewaluacji WER (E7)."""
    argv = [
        py,
        script("eval_wer_fleurs.py"),
        "--fleurs-dir",
        str(fleurs_dir),
        "--lang",
        lang,
        "--model",
        model,
        "--compute-type",
        "int8_float16",
        "--device",
        "cuda",
    ]
    if quick:
        argv += ["--limit", "5"]
    argv += ["--out", str(dest)]
    return argv


def build_stages(out_dir: Path, workdir: Path, machine: str, quick: bool) -> list[Stage]:
    paths = default_paths()
    py = PYTHON
    e0 = Stage(
        "E0",
        STAGE_NAMES["E0"],
        [
            Step(
                "doctor",
                [py, script("doctor.py"), "--profile", "gpu"],
                profil_zadany="gpu",
                wymaga_profilu_gpu=False,
            ),
            Step(
                "nvidia_smi",
                [],
                profil_zadany="n/d",
                wymaga_profilu_gpu=False,
                kind="builtin",
                builtin="e0_nvidia",
            ),
            Step(
                "cuda_sesje",
                [py, script("rtx_preflight.py")],
                profil_zadany="gpu",
                wymaga_profilu_gpu=True,
            ),
            Step(
                "ffmpeg_nv",
                [],
                profil_zadany="n/d",
                wymaga_profilu_gpu=False,
                kind="builtin",
                builtin="e0_ffmpeg",
            ),
            Step(
                "dysk",
                [],
                profil_zadany="n/d",
                wymaga_profilu_gpu=False,
                kind="builtin",
                builtin="e0_disk",
            ),
            Step(
                "zbiory",
                [],
                profil_zadany="n/d",
                wymaga_profilu_gpu=False,
                kind="builtin",
                builtin="e0_assets",
            ),
        ],
        [paths["video2"], paths["pp4av"], paths["models"]],
        wymaga_cuda=True,
    )

    art = out_dir / "quick" if quick else out_dir
    video2 = str(paths["video2"])
    e1_samples = ["720p"] if quick else ["720p", "1080p", "4k"]
    e1_frames = "5" if quick else "20"

    def e1_argv(profile: str, dest: Path, *, force_cpu: bool) -> list[str]:
        argv = [
            py, script("bench_gpu.py"), "--profile", profile, "--samples", *e1_samples,
            "--frames", e1_frames, "--no-whisper", "--output", str(dest),
        ]  # fmt: skip
        return argv + ["--force-cpu"] if force_cpu else argv

    e1_gpu = art / "E1" / "bench_gpu.json"
    e1_cpu = art / "E1" / "bench_cpu.json"
    e1 = Stage(
        "E1",
        STAGE_NAMES["E1"],
        [
            Step(
                "gpu",
                e1_argv("gpu", e1_gpu, force_cpu=False),
                profil_zadany="gpu",
                artifacts=[str(e1_gpu)],
            ),
            Step(
                "cpu",
                e1_argv("gpu", e1_cpu, force_cpu=True),  # te same modele co GPU, urządzenie CPU
                profil_zadany="cpu",
                wymaga_profilu_gpu=False,
                artifacts=[str(e1_cpu)],
            ),
        ],
        [],
        wymaga_cuda=True,
    )

    e2_out = art / "E2" / "ffmpeg_bench.json"
    e2_heights = ["720"] if quick else ["720", "1080", "2160"]
    e2 = Stage(
        "E2",
        STAGE_NAMES["E2"],
        [
            Step(
                "codec",
                [
                    py,
                    script("ffmpeg_bench.py"),
                    "--input",
                    video2,
                    "--seconds",
                    "5" if quick else "20",
                    "--heights",
                    *e2_heights,
                    "--output",
                    str(e2_out),
                ],  # fmt: skip
                profil_zadany="n/d",
                wymaga_profilu_gpu=False,
                artifacts=[str(e2_out)],
            )
        ],
        [paths["video2"]],
    )

    e3_steps: list[Step] = []
    raw = art / "E3" / "raw"
    for height, tag in ((720, "720p"), (1080, "1080p"), (2160, "4k")):
        if quick and height != 720:
            continue
        for profile in ("gpu", "dev"):
            if quick and profile != "gpu":
                continue
            e3_steps.append(
                Step(
                    f"{tag}_{profile}",
                    [
                        py,
                        script("measure_pipeline.py"),
                        "--machine",
                        machine,
                        "--profile",
                        profile,
                        "--input",
                        video2,
                        "--duration",
                        "5" if quick else "20",
                        "--height",
                        str(height),
                        "--tag",
                        f"{tag}_{profile}",
                        "--out-dir",
                        str(raw),
                    ],  # fmt: skip
                    profil_zadany=profile,
                    wymaga_profilu_gpu=(profile == "gpu"),
                )
            )
    e3 = Stage("E3", STAGE_NAMES["E3"], e3_steps, [paths["video2"]])

    e4_steps: list[Step] = []
    models = ("small",) if quick else E4_WHISPER_MODELS
    for model in models:
        for scenario, tag in (("parallel", "naraz"), ("sequential", "sekw")):
            dest = art / "E4" / "raw" / f"{tag}_{model}.json"
            e4_steps.append(
                Step(
                    f"{tag}_{model}",
                    [
                        py,
                        script("bench_gpu.py"),
                        "--profile",
                        "gpu",
                        "--vram-only",
                        "--scenario",
                        scenario,
                        "--compute-type",
                        "int8_float16",
                        "--whisper-model",
                        model,
                        "--samples",
                        "720p" if quick else "1080p",
                        "--frames",
                        "5" if quick else "20",
                        "--output",
                        str(dest),
                    ],  # fmt: skip
                    artifacts=[str(dest)],
                )
            )
    e4 = Stage("E4", STAGE_NAMES["E4"], e4_steps, [paths["models"]])

    e5_bench = art / "E5" / "kafelki_n.json"
    e5_base = art / "E5" / "pp4av_baseline.jsonl"
    e5_prof = art / "E5" / "pp4av_profil.jsonl"
    group_args = ["--per-group", "3"] if quick else []
    e5 = Stage(
        "E5",
        STAGE_NAMES["E5"],
        [
            Step(
                "bench_n",
                [
                    py,
                    script("eksperyment_skala.py"),
                    "--bench-video",
                    video2,
                    "--bench-configs",
                    "baseline,profil",
                    "--tiles-n",
                    "1,5" if quick else "1,3,5,10",
                    "--heights",
                    "720" if quick else "720,1080,2160",
                    "--frames",
                    "8" if quick else "60",
                    "--profile",
                    "gpu",
                    "--device",
                    "cuda",
                    "--out",
                    str(e5_bench),
                ],  # fmt: skip
                artifacts=[str(e5_bench)],
            ),
            Step(
                "pp4av_baseline",
                [
                    py,
                    script("eksperyment_skala.py"),
                    "--config",
                    "baseline",
                    "--profile",
                    "gpu",
                    "--device",
                    "cuda",
                    *group_args,
                    "--out",
                    str(e5_base),
                ],  # fmt: skip
                artifacts=[str(e5_base)],
            ),
            Step(
                "pp4av_profil",
                [
                    py,
                    script("eksperyment_skala.py"),
                    "--config",
                    "profil",
                    "--profile",
                    "gpu",
                    "--device",
                    "cuda",
                    *group_args,
                    "--out",
                    str(e5_prof),
                ],  # fmt: skip
                artifacts=[str(e5_prof)],
            ),
        ],
        [paths["video2"], paths["pp4av"]],
    )

    e6_dir = art / "E6"
    e6_steps: list[Step] = []
    # (zbiór, indeks, detektory, wysokości progowe wg docs/zbior_testowy.md)
    evals = (
        ("pp4av", paths["pp4av"], "face,plate", "24,48"),
        ("wider_face_val", paths["wider"], "face", "24,32,48"),
        ("textocr", paths["textocr"], "text", "24,48"),
    )
    for dataset, index, detectors, heights_px in evals:
        for tiles in ("off", "profile"):
            run_name = f"{dataset}_{tiles}"
            jsonl = e6_dir / f"{run_name}.jsonl"
            limit = ["--limit", "20"] if quick else []
            force_m = ["--force-measurement"] if quick else []
            e6_steps.append(
                Step(
                    run_name,
                    [
                        py,
                        script("run_detectors.py"),
                        "--index",
                        str(index),
                        "--split",
                        "all",
                        "--profile",
                        "gpu",
                        "--device",
                        "cuda",
                        "--detectors",
                        detectors,
                        "--min-conf",
                        "0.05",
                        "--tiles",
                        tiles,
                        "--progress-every",
                        "25",
                        *limit,
                        "--output",
                        str(jsonl),
                    ],  # fmt: skip
                    artifacts=[str(jsonl)],
                )
            )
            e6_steps.append(
                Step(
                    f"{run_name}_protocol",
                    [
                        py,
                        script("eval_detections.py"),
                        "--protocol",
                        "--index",
                        str(index),
                        "--pred-jsonl",
                        str(jsonl),
                        "--machine",
                        machine,
                        "--measure-dir",
                        str(e6_dir),
                        "--tag",
                        run_name,
                        "--min-height-px",
                        heights_px,
                        "--coverage-min",
                        "0.5",
                        *force_m,
                    ],  # fmt: skip
                    profil_zadany="n/d",
                    wymaga_profilu_gpu=False,
                )
            )
            e6_steps.append(
                Step(
                    f"{run_name}_progi",
                    [
                        py,
                        script("eval_detections.py"),
                        "--index",
                        str(index),
                        "--pred-jsonl",
                        str(jsonl),
                        "--machine",
                        machine,
                        "--thresholds",
                        THRESHOLDS,
                        "--measure-dir",
                        str(e6_dir),
                        "--tag",
                        run_name,
                        *force_m,
                    ],  # fmt: skip
                    profil_zadany="n/d",
                    wymaga_profilu_gpu=False,
                )
            )
    e6 = Stage(
        "E6", STAGE_NAMES["E6"], e6_steps, [paths["pp4av"], paths["wider"], paths["textocr"]]
    )

    e7_steps: list[Step] = []
    if not quick:
        e7_steps.append(
            Step(
                "modele",
                [py, script("download_models.py"), "--profile", "gpu",
                 "--whisper-extra", ",".join(m for m in E7_MODELS if m != "small")],
                profil_zadany="n/d",
                wymaga_profilu_gpu=False,
            )
        )  # fmt: skip
    for lang in ("pl", "en"):
        for model in ("base",) if quick else E7_MODELS:
            dest = art / "E7" / f"{lang}_{model}.json"
            e7_steps.append(
                Step(
                    f"{lang}_{model}",
                    e7_eval_argv(py, paths["fleurs"], lang, model, dest, quick=quick),
                    artifacts=[str(dest)],
                )
            )
    e7 = Stage("E7", STAGE_NAMES["E7"], e7_steps, [paths["fleurs"]])

    e8_raw = art / "E8" / "raw"
    e8_out = Path(tempfile.gettempdir()) / "rtx_session_e8"  # wyniki wideo poza repo
    e8_steps: list[Step] = []
    for name in ("video2", "video1"):
        if quick and name != "video2":
            continue
        if quick:
            argv = [
                py, script("measure_pipeline.py"), "--machine", machine, "--profile", "gpu",
                "--input", video2, "--duration", "10", "--height", "720",
                "--tag", "e8_quick", "--out-dir", str(e8_raw),
            ]  # fmt: skip
        else:
            argv = [
                py, script("measure_video_samples.py"), "--machine", machine, "--profile", "gpu",
                "--only", name, "--out-dir", str(e8_raw), "--output-dir", str(e8_out),
            ]  # fmt: skip
        e8_steps.append(Step(name, argv))
    if not quick:
        e8_steps.append(
            Step(
                "restore",
                [
                    py,
                    script("measure_restore.py"),
                    "--machine",
                    machine,
                    "--profile",
                    "gpu",
                    "--input",
                    video2,
                    "--out-dir",
                    str(e8_raw),
                ],  # fmt: skip
            )
        )
    audio_json = e8_raw / ("audio_1min.json" if quick else "audio_30min.json")
    e8_steps.append(
        Step(
            "audio_1min" if quick else "audio_30min",
            [
                py,
                script("bench_audio.py"),
                video2,
                "--profile",
                "gpu",
                "--lang",
                "en",
                "--repeat",
                "1",
                "--loop-minutes",
                "1" if quick else "30",
                "--out",
                str(audio_json),
            ],  # fmt: skip
        )
    )
    e8 = Stage("E8", STAGE_NAMES["E8"], e8_steps, [paths["video1"], paths["video2"]])

    for stage_obj in (e1, e2, e3, e4, e5, e6, e7, e8):
        for st in stage_obj.kroki:
            st.argv_quick = st.argv  # kroki E1-E8 są już zbudowane pod --quick

    e9_dir = art / "E9" / "raw"
    scrfd_env = os.environ.get(SCRFD_ENV)
    bench_argv = [
        py, script("eksperyment_detektora.py"), "bench", "--device", "cuda", "--profile", "gpu",
        "--machine", machine, "--models", "yunet,scrfd10g",
        "--variants", "a" if quick else "a,b,c",
        "--repeat", "5" if quick else "30", "--warmup", "1" if quick else "5",
        "--out-dir", str(e9_dir),
    ]  # fmt: skip
    if scrfd_env:
        bench_argv += ["--scrfd-weights", scrfd_env]
    e9 = Stage(
        "E9",
        STAGE_NAMES["E9"],
        [
            Step(
                "wagi",
                [],
                profil_zadany="n/d",
                wymaga_profilu_gpu=False,
                kind="builtin",
                builtin="e9_wagi",
            ),
            Step("bench", bench_argv, requires=["wagi"], artifacts=[str(e9_dir)]),
        ],
        [Path(scrfd_env)] if scrfd_env else [],
        opt_in=True,
    )
    for st in e9.kroki:
        st.argv_quick = st.argv or None
    return [e0, e1, e2, e3, e4, e5, e6, e7, e8, e9]


def select_stages(
    stages: list[Stage], only: list[str] | None, skip: list[str] | None
) -> list[Stage]:
    chosen = [s for s in stages if not s.opt_in]  # E9 tylko na wyraźne życzenie
    if only:
        wanted = {item.upper() for item in only}
        unknown = wanted - set(STAGE_IDS)
        if unknown:
            raise SystemExit("Nieznane etapy: " + ", ".join(sorted(unknown)))
        chosen = [s for s in stages if s.id in wanted]
    if skip:
        banned = {item.upper() for item in skip}
        chosen = [s for s in chosen if s.id not in banned]
    return chosen


def result_path(out_dir: Path, stage_id: str, step: str, quick: bool) -> Path:
    root = out_dir / "quick" if quick else out_dir
    return root / stage_id / f"{step}.json"


def step_done(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    return payload.get("status") == "ok"


def e0_ok(out_dir: Path, quick: bool) -> bool:
    root = out_dir / "quick" if quick else out_dir
    folder = root / "E0"
    if not folder.is_dir():
        return False
    needed = ["doctor", "nvidia_smi", "cuda_sesje", "ffmpeg_nv", "dysk", "zbiory"]
    return all(step_done(folder / f"{name}.json") for name in needed)


def history_seconds(stage_id: str, step: str, quick: bool) -> float | None:
    root = _ROOT / "docs" / "pomiary" / "rtx_session"
    if not root.is_dir():
        return None
    values: list[float] = []
    pattern = f"quick/{stage_id}/{step}.json" if quick else f"{stage_id}/{step}.json"
    for path in root.glob(f"*/{pattern}"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if payload.get("status") != "ok":
            continue
        value = payload.get("meta", {}).get("czas_s", payload.get("czas_s"))
        if isinstance(value, (int, float)):
            values.append(float(value))
    if not values:
        return None
    return float(statistics.median(values))


def format_eta(seconds: float | None) -> str:
    if seconds is None:
        return "nieznany"
    if seconds < 90:
        return f"{seconds:.0f} s"
    return f"{seconds / 60:.1f} min"


def dry_run(
    stages: list[Stage],
    out_dir: Path,
    workdir: Path,
    quick: bool,
    force: bool,
) -> int:
    print(f"Plan sesji RTX ({'quick' if quick else 'pełny'}), katalog {out_dir}")
    print(f"workdir: {workdir}")
    for label, path in (("out-dir", out_dir), ("workdir", workdir)):
        probe = path if path.exists() else path.parent
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        free = shutil.disk_usage(probe).free / 1024**3
        print(f"wolne miejsce ({label}): {free:.1f} GB")
    total_known = 0.0
    unknown = 0
    for stage in stages:
        print(f"\n{stage.id} {stage.nazwa}")
        for item in stage.wejscia:
            if item.exists():
                size = item.stat().st_size if item.is_file() else 0
                print(f"  wejście {item.name}: jest ({size} B)")
            else:
                print(f"  wejście {item.name}: BRAK")
        steps = steps_for_run(stage, quick)
        for step in steps:
            path = result_path(out_dir, stage.id, step.name, quick)
            state = "zrobiony" if step_done(path) and not force else "do uruchomienia"
            eta = history_seconds(stage.id, step.name, quick)
            if eta is None:
                unknown += 1
            else:
                total_known += eta
            argv = step.argv_quick if quick and step.argv_quick else step.argv
            shown = subprocess.list2cmdline(argv) if argv else step.builtin
            print(f"  [{step.name}] {state}; czas {format_eta(eta)}; {shown}")
    print(
        f"\nSzacunek znany: {format_eta(total_known) if total_known else 'nieznany'}; "
        f"kroki bez historii: {unknown}"
    )
    return 0


def steps_for_run(stage: Stage, quick: bool) -> list[Step]:
    if not quick:
        return list(stage.kroki)
    chosen: list[Step] = []
    for step in stage.kroki:
        if step.argv_quick is not None or step.kind == "builtin" or stage.id == "E0":
            chosen.append(step)
        elif step.optional:
            chosen.append(step)
    if not chosen:
        chosen = list(stage.kroki[:1])
    return chosen


def log_line(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(text.rstrip() + "\n")


def summary_line(stage_id: str, step: str, record: dict[str, Any]) -> str:
    meta = record.get("meta", {})
    status = str(record.get("status", "?")).upper()
    czas = meta.get("czas_s")
    czas_s = f"{czas:.0f} s" if isinstance(czas, (int, float)) else "? s"
    profil = meta.get("profil_faktyczny", "?")
    check = meta.get("kontrola_krzyzowa", {})
    zgodnosc = check.get("wynik", "?") if isinstance(check, dict) else check
    vram = check.get("vram_szczyt_mb") if isinstance(check, dict) else None
    util = check.get("gpu_util_max") if isinstance(check, dict) else None
    vram_s = f"{vram / 1024:.1f} GB" if isinstance(vram, (int, float)) else "n/d"
    util_s = f"{util:.0f}%" if isinstance(util, (int, float)) else "n/d"
    extra = record.get("metryka") or ""
    extra_s = f" | {extra}" if extra else ""
    return (
        f"[{stage_id}/{step}] {status} {czas_s} | profil {profil} ({zgodnosc}) | "
        f"VRAM szczyt {vram_s} | GPU-Util max {util_s}{extra_s} | {stage_id}/{step}.json"
    )


def collect_meta(
    *,
    machine: str,
    requested: str,
    actual: dict[str, Any] | None,
    check: str,
    samples_summary: dict[str, Any],
    profile: str,
    warnings: list[str],
    commit: str,
    clean: bool,
    freeze: dict[str, str],
    smi: dict[str, Any],
    versions: dict[str, str | None],
    seconds: float,
    returncode: int,
    argv: list[str],
    quick: bool,
    artifacts: list[str],
) -> dict[str, Any]:
    model = smi.get("model") or "nieznany"
    return {
        "data": date.today().isoformat(),
        "maszyna": f"{machine} ({model})",
        "profil_zadany": requested,
        "profil_faktyczny": profile,
        "actual_profile": actual,
        "kontrola_krzyzowa": {"wynik": check, **samples_summary},
        "ostrzezenia": warnings,
        "commit": commit,
        "drzewo_czyste": clean,
        "pip_freeze": freeze,
        "nvidia_smi": smi,
        "wersje": versions,
        "czas_s": round(seconds, 2),
        "kod_wyjscia": returncode,
        "argv": argv,
        "quick": quick,
        "artefakty": artifacts,
    }


@dataclass
class StageSummary:
    """Wynik hooka etapu: linie do konsoli, ostrzeżenia, dane do JSON i łatki rekordów kroków."""

    lines: list[str]
    warnings: list[str] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)
    patches: dict[str, dict[str, Any]] = field(default_factory=dict)


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _stage_root(out_dir: Path, stage_id: str, quick: bool) -> Path:
    return (out_dir / "quick" if quick else out_dir) / stage_id


def _step_record(out_dir: Path, stage_id: str, step: str, quick: bool) -> dict[str, Any] | None:
    return _load_json(result_path(out_dir, stage_id, step, quick))


def _check_of(record: dict[str, Any] | None) -> dict[str, Any]:
    if not record:
        return {}
    check = record.get("meta", {}).get("kontrola_krzyzowa", {})
    return check if isinstance(check, dict) else {}


def _fps_rows(payload: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for row in payload.get("results", []):
        metric = str(row.get("metric", ""))
        if metric.startswith("FPS ") and isinstance(row.get("value"), (int, float)):
            found[(str(row.get("sample")), metric)] = row
    return found


def _vram_for(payload: dict[str, Any], sample: str, metric: str) -> float | None:
    wanted = "VRAM " + metric[len("FPS ") :]
    for row in payload.get("results", []):
        if (
            str(row.get("sample")) == sample
            and str(row.get("metric", "")).startswith(wanted)
            and isinstance(row.get("value"), (int, float))
        ):
            return float(row["value"])
    return None


def compare_e1(gpu: dict[str, Any], cpu: dict[str, Any]) -> list[dict[str, Any]]:
    """Porównanie FPS GPU i CPU dla każdego modelu i próbki; ``alarm`` gdy GPU < 2x CPU."""
    gmap, cmap = _fps_rows(gpu), _fps_rows(cpu)
    rows: list[dict[str, Any]] = []
    for (sample, metric), grow in gmap.items():
        crow = cmap.get((sample, metric))
        fps_gpu = float(grow["value"])
        fps_cpu = float(crow["value"]) if crow else None
        ratio = round(fps_gpu / fps_cpu, 2) if fps_cpu else None
        silent_cpu = "UWAGA" in str(grow.get("notes", ""))
        rows.append(
            {
                "probka": sample,
                "model": metric[len("FPS ") :],
                "fps_gpu": round(fps_gpu, 2),
                "fps_cpu": None if fps_cpu is None else round(fps_cpu, 2),
                "przyspieszenie": ratio,
                "vram_gpu_mb": _vram_for(gpu, sample, metric),
                "alarm": silent_cpu or ratio is None or ratio < E1_MIN_SPEEDUP,
                "powod": (
                    "sesja GPU zgłosiła CPU"
                    if silent_cpu
                    else "brak pomiaru CPU"
                    if ratio is None
                    else f"GPU {ratio}x < {E1_MIN_SPEEDUP:.0f}x CPU"
                    if ratio < E1_MIN_SPEEDUP
                    else ""
                ),
            }
        )
    return rows


def hook_e1(out_dir: Path, quick: bool) -> StageSummary | None:
    root = _stage_root(out_dir, "E1", quick)
    gpu = _load_json(root / "bench_gpu.json")
    cpu = _load_json(root / "bench_cpu.json")
    if gpu is None or cpu is None:
        return None
    rows = compare_e1(gpu, cpu)
    alarms = [f"{r['probka']} {r['model']}: {r['powod']}" for r in rows if r["alarm"]]
    lines = ["E1 GPU kontra CPU (kl./s):"]
    for r in rows:
        vram = f", VRAM {r['vram_gpu_mb']:.0f} MB" if r["vram_gpu_mb"] is not None else ""
        lines.append(
            f"  {r['probka']:>6} {r['model']}: GPU {r['fps_gpu']}, CPU {r['fps_cpu']}, "
            f"x{r['przyspieszenie']}{vram}" + ("  <-- ALARM" if r["alarm"] else "")
        )
    warnings = ["ALARM E1: " + a for a in alarms]
    patch = {"alarmy": alarms, "porownanie_gpu_cpu": rows}
    return StageSummary(lines, warnings, {"porownanie": rows, "alarmy": alarms}, {"gpu": patch})


def hook_e2(out_dir: Path, quick: bool) -> StageSummary | None:
    payload = _load_json(_stage_root(out_dir, "E2", quick) / "ffmpeg_bench.json")
    if payload is None:
        return None
    lines = ["E2 ffmpeg (fps całego fragmentu, GPU kontra CPU):"]
    warnings: list[str] = []
    for item in payload.get("wyniki", []):
        modes = item.get("tryby", {})
        speed = item.get("przyspieszenie", {})

        def fps(name: str, modes: dict[str, Any] = modes) -> Any:
            return modes.get(name, {}).get("fps")

        lines.append(
            f"  {item.get('wysokosc')}p ({item.get('skalowanie')}): "
            f"dekodowanie cuvid {fps('dekodowanie_cuvid')} vs CPU {fps('dekodowanie_cpu')} "
            f"(x{speed.get('dekodowanie_gpu_vs_cpu')}); "
            f"kodowanie nvenc {fps('kodowanie_nvenc')} vs x264 {fps('kodowanie_libx264')} "
            f"(x{speed.get('kodowanie_gpu_vs_cpu')})"
        )
        if item.get("skalowanie_syntetyczne"):
            warnings.append(f"{item.get('wysokosc')}p: skalowanie syntetyczne (powiększenie)")
    for failed in payload.get("bledy_gpu", []):
        warnings.append(f"E2 błąd GPU: {failed}")
    return StageSummary(lines, warnings, {"wyniki": payload.get("wyniki", [])})


def _bound_verdict(profile: str, check: dict[str, Any]) -> str:
    util = check.get("gpu_util_srednia")
    cpu = check.get("cpu_srednia")
    if not isinstance(cpu, (int, float)):
        return "nieznane (brak próbek CPU)"
    if profile == "dev":
        return "CPU" if cpu > E3_CPU_BOUND else "niejednoznaczne"
    if not isinstance(util, (int, float)):
        return "nieznane (brak próbek GPU)"
    if util < E3_GPU_UTIL_BOUND and cpu > E3_CPU_BOUND:
        return "CPU"
    if util >= E3_GPU_UTIL_BOUND:
        return "GPU"
    return "niejednoznaczne"


def hook_e3(out_dir: Path, quick: bool) -> StageSummary | None:
    root = _stage_root(out_dir, "E3", quick)
    raw = root / "raw"
    lines = ["E3 pipeline (RTF = czas / czas próbki):"]
    rows: list[dict[str, Any]] = []
    for tag in ("720p", "1080p", "4k"):
        for profile in ("gpu", "dev"):
            step = f"{tag}_{profile}"
            record = _step_record(out_dir, "E3", step, quick)
            files = sorted(raw.glob(f"*_pipeline_{step}.json")) if raw.is_dir() else []
            payload = _load_json(files[-1]) if files else None
            if record is None or payload is None:
                continue
            wynik = payload.get("wynik") or {}
            rtf = wynik.get("wspolczynnik_do_czasu_rzeczywistego")
            check = _check_of(record)
            rows.append(
                {
                    "rozdzielczosc": tag,
                    "profil": profile,
                    "rtf": rtf,
                    "razem_s": wynik.get("razem_s"),
                    "czas_probki_s": wynik.get("czas_probki_s"),
                    "etapy_s": wynik.get("etapy_s"),
                    "szacunek_s": {
                        f"{int(sec)}s": round(rtf * sec, 1)
                        if isinstance(rtf, (int, float))
                        else None
                        for sec in E3_ESTIMATES_S
                    },
                    "gpu_util_srednia": check.get("gpu_util_srednia"),
                    "gpu_util_max": check.get("gpu_util_max"),
                    "cpu_srednia": check.get("cpu_srednia"),
                    "cpu_max": check.get("cpu_max"),
                    "vram_szczyt_mb": check.get("vram_szczyt_mb"),
                    "ograniczenie": _bound_verdict(profile, check),
                }
            )
    if not rows:
        return None
    for r in rows:
        est = r["szacunek_s"]
        lines.append(
            f"  {r['rozdzielczosc']:>5} {r['profil']}: RTF {r['rtf']}, 138 s -> {est['138s']} s, "
            f"30 min -> {est['1800s']} s | GPU-Util śr/max {r['gpu_util_srednia']}/"
            f"{r['gpu_util_max']}%, CPU śr/max {r['cpu_srednia']}/{r['cpu_max']}% | "
            f"ograniczenie: {r['ograniczenie']}"
        )
        stages = r.get("etapy_s")
        if isinstance(stages, dict):
            lines.append("         etapy: " + ", ".join(f"{k} {v} s" for k, v in stages.items()))
    gpu_rows = [r for r in rows if r["profil"] == "gpu"]
    verdicts = sorted({str(r["ograniczenie"]) for r in gpu_rows})
    overall = ", ".join(verdicts) if verdicts else "brak pomiarów gpu"
    lines.append(f"  Podsumowanie: etap (profil gpu) ograniczony przez: {overall}")
    warnings = []
    if "CPU" in verdicts:
        warnings.append("E3: pipeline ograniczony przez CPU (GPU-Util < 40% przy CPU > 80%)")
    return StageSummary(lines, warnings, {"wiersze": rows, "ograniczenie_gpu": overall})


def bench_peak_mb(path: Path) -> float | None:
    """Szczyt na karcie (MB) z wierszy VRAM raportu bench_gpu (pole notes)."""
    payload = _load_json(path)
    if payload is None:
        return None
    peaks: list[float] = []
    for row in payload.get("results", []):
        match = re.search(r"szczyt na karcie (\d+) MB", str(row.get("notes", "")))
        if match:
            peaks.append(float(match.group(1)))
    return max(peaks) if peaks else None


def hook_e4(out_dir: Path, quick: bool) -> StageSummary | None:
    root = _stage_root(out_dir, "E4", quick)
    rows: list[dict[str, Any]] = []
    for model in E4_WHISPER_MODELS:
        for tag, label in (("naraz", "dwa procesy naraz"), ("sekw", "sekwencyjnie")):
            record = _step_record(out_dir, "E4", f"{tag}_{model}", quick)
            if record is None:
                continue
            check = _check_of(record)
            candidates = [
                v
                for v in (
                    check.get("vram_szczyt_mb"),
                    bench_peak_mb(root / "raw" / f"{tag}_{model}.json"),
                )
                if isinstance(v, (int, float))
            ]
            peak = max(candidates) if candidates else None
            if record.get("status") != "ok" or peak is None:
                fits = "nieznane"
            else:
                fits = "tak" if peak <= E4_VRAM_LIMIT_MB else "nie"
            rows.append(
                {
                    "model_whisper": model,
                    "tryb": label,
                    "vram_szczyt_mb": peak,
                    "miesci_sie_8gb": fits,
                }
            )
    if not rows:
        return None
    lines = ["E4 VRAM (YuNet + tablice + tekst + Whisper int8_float16):"]
    for r in rows:
        peak = r["vram_szczyt_mb"]
        peak_s = "n/d" if peak is None else f"{peak:.0f} MB"
        lines.append(
            f"  whisper {r['model_whisper']}, {r['tryb']}: szczyt {peak_s}, "
            f"mieści się w 8 GB: {r['miesci_sie_8gb']}"
        )
    warnings = []
    for model in E4_WHISPER_MODELS:
        naraz = [r for r in rows if r["model_whisper"] == model and r["tryb"].endswith("naraz")]
        sekw = [r for r in rows if r["model_whisper"] == model and r["tryb"] == "sekwencyjnie"]
        if naraz and naraz[0]["miesci_sie_8gb"] == "nie":
            fallback = sekw[0]["miesci_sie_8gb"] if sekw else "nieznane"
            warnings.append(
                f"E4: whisper {model} naraz NIE mieści się w 8 GB; sekwencyjnie: {fallback}"
            )
    return StageSummary(lines, warnings, {"wiersze": rows})


def hook_e5(out_dir: Path, quick: bool) -> StageSummary | None:
    payload = _load_json(_stage_root(out_dir, "E5", quick) / "kafelki_n.json")
    if payload is None or not payload.get("wynik"):
        return None
    rows: list[dict[str, Any]] = list(payload["wynik"])
    lines = ["E5 kafelki (ms na obraz: mediana / p95; VRAM szczyt karty):"]
    warnings: list[str] = []
    for r in rows:
        peak = r.get("vram_szczyt_mb")
        lines.append(
            f"  {r.get('konfiguracja')} {r.get('wysokosc')}p N={r.get('n')}: "
            f"{r.get('ms_mediana')} / {r.get('ms_p95')} ms, "
            f"VRAM {'n/d' if peak is None else f'{peak:.0f} MB'}"
        )
    if any(r.get("vram_szczyt_mb") is None for r in rows):
        warnings.append("E5: brak pomiaru VRAM (pynvml) w części punktów")
    # narzut kafelków: profil / baseline dla tych samych (wysokość, N)
    base = {(r["wysokosc"], r["n"]): r for r in rows if r.get("konfiguracja") == "baseline"}
    overhead: list[dict[str, Any]] = []
    for r in rows:
        ref = base.get((r["wysokosc"], r["n"]))
        if r.get("konfiguracja") == "profil" and ref and ref.get("ms_mediana"):
            ratio = round(r["ms_mediana"] / ref["ms_mediana"], 2) if r.get("ms_mediana") else None
            overhead.append({"wysokosc": r["wysokosc"], "n": r["n"], "profil_do_baseline": ratio})
    for item in overhead:
        lines.append(
            f"  narzut kafelków {item['wysokosc']}p N={item['n']}: x{item['profil_do_baseline']}"
        )
    return StageSummary(lines, warnings, {"wiersze": rows, "narzut_kafelkow": overhead})


E6_RUNS = tuple(
    f"{dataset}_{tiles}"
    for dataset in ("pp4av", "wider_face_val", "textocr")
    for tiles in ("off", "profile")
)


def _jsonl_images(path: Path) -> int | None:
    """Liczba obrazów już zapisanych w JSONL (bez wiersza ``_meta``)."""
    if not path.is_file():
        return None
    count = 0
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if line.strip() and not line.startswith('{"_meta"'):
                count += 1
    return count


def _fmt_pct(cell: dict[str, Any] | None) -> str:
    if not cell or cell.get("wartosc") is None:
        return "n/d"
    return f"{cell['wartosc'] * 100:.1f}% ({cell['k']}/{cell['n']})"


def e6_table_rows(root: Path) -> list[dict[str, Any]]:
    """Wiersze: zbiór, scope (split), typ, konfiguracja kafelków, przekrój rozmiaru, metryki."""
    rows: list[dict[str, Any]] = []
    for run in E6_RUNS:
        dataset, _, tiles = run.rpartition("_")
        files = sorted(root.glob(f"*_protokol_{run}.json"))
        record = _load_json(files[-1]) if files else None
        if record is None:
            continue
        for scope, body in (record.get("wynik") or {}).items():
            for kind, slices in (body.get("typy") or {}).items():
                for slice_name, cells in slices.items():
                    rows.append(
                        {
                            "zbior": dataset,
                            "scope": scope,
                            "typ": kind,
                            "kafelki": tiles,
                            "przekroj": slice_name,
                            "obrazy": body.get("obrazy"),
                            "recall_iou": cells.get("recall_iou"),
                            "precision_iou": cells.get("precision_iou"),
                            "recall_pokrycie": cells.get("recall_pokrycie"),
                        }
                    )
    return rows


def e6_markdown(rows: list[dict[str, Any]]) -> str:
    out = [
        "| zbiór | scope | typ | kafelki | przekrój | recall IoU | precision IoU "
        "| recall pokrycie |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        out.append(
            f"| {r['zbior']} | {r['scope']} | {r['typ']} | {r['kafelki']} | {r['przekroj']} | "
            f"{_fmt_pct(r['recall_iou'])} | {_fmt_pct(r['precision_iou'])} | "
            f"{_fmt_pct(r['recall_pokrycie'])} |"
        )
    return "\n".join(out) + "\n"


def hook_e6(out_dir: Path, quick: bool) -> StageSummary | None:
    root = _stage_root(out_dir, "E6", quick)
    progress: dict[str, int | None] = {run: _jsonl_images(root / f"{run}.jsonl") for run in E6_RUNS}
    if all(v is None for v in progress.values()):
        return None
    rows = e6_table_rows(root)
    thresholds: dict[str, Any] = {}
    for run in E6_RUNS:
        files = sorted(root.glob(f"*_progi_{run}.json"))
        record = _load_json(files[-1]) if files else None
        if record is not None:
            thresholds[run] = record.get("progi_wybrane_na_dev")
    lines = ["E6 ewaluacje (obrazy w JSONL, próg zapisu 0,05):"]
    for run, count in progress.items():
        if count is not None:
            lines.append(f"  {run}: {count} obrazów w JSONL")
    lines.append(f"  tabela protokołu: {len(rows)} wierszy (E6/tabela.md)")
    for run, chosen in thresholds.items():
        lines.append(f"  progi wybrane na dev {run}: {chosen}")
    if rows:
        table = e6_markdown(rows)
        root.mkdir(parents=True, exist_ok=True)
        (root / "tabela.md").write_text(table, encoding="utf-8", newline="\n")
    with_rows = {f"{r['zbior']}_{r['kafelki']}" for r in rows}
    warnings = [
        f"E6: brak wyników protokołu dla {run}"
        for run in E6_RUNS
        if progress.get(run) and run not in with_rows
    ]
    return StageSummary(
        lines,
        warnings,
        {"postep_obrazow": progress, "progi_wybrane_na_dev": thresholds, "wiersze": rows},
    )


def hook_e7(out_dir: Path, quick: bool) -> StageSummary | None:
    root = _stage_root(out_dir, "E7", quick)
    rows: list[dict[str, Any]] = []
    for lang in ("pl", "en"):
        for model in E7_MODELS:
            payload = _load_json(root / f"{lang}_{model}.json")
            if payload is None:
                continue
            rows.append(
                {
                    "jezyk": lang,
                    "model": model,
                    "compute_type": payload.get("compute_type"),
                    "n": payload.get("n"),
                    "wer_surowy": payload.get("wer_surowy"),
                    "wer_znormalizowany": payload.get("wer_znormalizowany"),
                    "rtf": payload.get("rtf"),
                    "vram_szczyt_mb": payload.get("vram_szczyt_mb"),
                }
            )
    if not rows:
        return None

    def pct(value: Any) -> str:
        return "n/d" if not isinstance(value, (int, float)) else f"{value * 100:.1f}%"

    lines = ["E7 WER FLEURS (test, int8_float16):"]
    warnings: list[str] = []
    for r in rows:
        rtf = r["rtf"]
        vram = r["vram_szczyt_mb"]
        lines.append(
            f"  {r['jezyk']} {r['model']}: WER surowy {pct(r['wer_surowy'])}, "
            f"znormalizowany {pct(r['wer_znormalizowany'])}, "
            f"RTF {'n/d' if rtf is None else f'{rtf:.3f}'}, "
            f"VRAM {'n/d' if vram is None else f'{vram:.0f} MB'}"
        )
        norm = r["wer_znormalizowany"]
        if isinstance(norm, (int, float)) and norm > E7_WER_TARGET:
            warnings.append(
                f"E7: {r['jezyk']} {r['model']} WER znormalizowany {pct(norm)} > cel "
                f"{E7_WER_TARGET * 100:.0f}%"
            )
    return StageSummary(lines, warnings, {"wiersze": rows})


def warning_type(item: Any) -> str:
    """Typ ostrzeżenia = pierwszy token przed ``:``, spacją albo ``(`` (bez treści szczegółów)."""
    text = str(item).strip()
    for sep in (":", " ", "("):
        text = text.split(sep, 1)[0]
    return text or "pusty"


def count_warnings(items: Any) -> dict[str, Any]:
    listed = list(items) if isinstance(items, (list, tuple)) else []
    types: dict[str, int] = {}
    for item in listed:
        key = warning_type(item)
        types[key] = types.get(key, 0) + 1
    return {"liczba": len(listed), "typy": dict(sorted(types.items()))}


def hook_e8(out_dir: Path, quick: bool) -> StageSummary | None:
    raw = _stage_root(out_dir, "E8", quick) / "raw"
    if not raw.is_dir():
        return None
    entries: dict[str, dict[str, Any]] = {}
    lines = ["E8 pełne nagrania:"]
    for name in ("video2", "video1"):
        files = sorted(raw.glob(f"*_{name}.json")) or sorted(raw.glob("*_pipeline_e8_quick.json"))
        if name == "video1" and quick:
            continue
        record = _load_json(files[-1]) if files else None
        if record is None:
            continue
        wynik = record.get("wynik") or {}
        warns = count_warnings(wynik.get("warnings", wynik.get("ostrzezenia")))
        entries[name] = {
            "etapy_s": wynik.get("etapy_s"),
            "razem_s": wynik.get("razem_s"),
            "rtf": wynik.get("wspolczynnik_do_czasu_rzeczywistego"),
            "detekcje": wynik.get("detekcje"),
            "warnings": warns,
        }
        lines.append(
            f"  {name}: razem {wynik.get('razem_s')} s, RTF "
            f"{wynik.get('wspolczynnik_do_czasu_rzeczywistego')}, "
            f"detekcje {wynik.get('detekcje')}, warnings {warns['liczba']} {warns['typy']}"
        )
        if isinstance(wynik.get("etapy_s"), dict):
            lines.append(
                "    etapy: " + ", ".join(f"{k} {v} s" for k, v in wynik["etapy_s"].items())
            )
    restore = sorted(raw.glob("*_odzyskiwanie.json"))
    record = _load_json(restore[-1]) if restore else None
    if record is not None:
        wynik = record.get("wynik") or {}
        warns = count_warnings(wynik.get("ostrzezenia"))
        entries["restore"] = {
            "odzyskiwanie_s": wynik.get("odzyskiwanie_s"),
            "czasy_s": wynik.get("czasy_s"),
            "warnings": warns,
        }
        lines.append(
            f"  restore_original: {wynik.get('odzyskiwanie_s')} s, warnings {warns['liczba']} "
            f"{warns['typy']}"
        )
    audio = _load_json(raw / ("audio_1min.json" if quick else "audio_30min.json"))
    if audio is not None and audio.get("runs"):
        last = audio["runs"][-1]
        entries["audio"] = {
            "audio_s": last.get("audio_s"),
            "total_s": last.get("total_s"),
            "asr_s": last.get("asr_s"),
            "rtf": last.get("rtf"),
            "detections": last.get("detections"),
        }
        lines.append(
            f"  audio {last.get('audio_s')} s: czas {last.get('total_s')} s, ASR "
            f"{last.get('asr_s')} s, RTF {last.get('rtf')}"
        )
    if not entries:
        return None
    total: dict[str, int] = {}
    count = 0
    for entry in entries.values():
        e8_warns = entry.get("warnings")
        if isinstance(e8_warns, dict):
            count += int(e8_warns["liczba"])
            for key, value in e8_warns["typy"].items():
                total[key] = total.get(key, 0) + int(value)
    lines.append(f"  warnings łącznie: {count}, typy {dict(sorted(total.items()))}")
    return StageSummary(
        lines, [], {"wpisy": entries, "warnings_lacznie": {"liczba": count, "typy": total}}
    )


def hook_e9(out_dir: Path, quick: bool) -> StageSummary | None:
    raw = _stage_root(out_dir, "E9", quick) / "raw"
    files = sorted(raw.glob("*_detektor_koszt.json")) if raw.is_dir() else []
    payload = _load_json(files[-1]) if files else None
    if payload is None:
        return None
    rows: list[dict[str, Any]] = list(payload.get("rows", []))
    weights = (_step_record(out_dir, "E9", "wagi", quick) or {}).get("wagi")
    lines = ["E9 koszt detektorów twarzy (RTX, ms/obraz mediana; VRAM szczyt ponad start):"]
    for r in rows:
        lines.append(
            f"  {r.get('model')} {r.get('variant')} {r.get('resolution')}: "
            f"{r.get('median_ms')} ms (śr. {r.get('mean_ms')}), kafelki {r.get('tiles')}, "
            f"VRAM {r.get('vram_peak_delta_mib', 'n/d')} MiB"
        )
    verdicts: dict[str, Any] = {}
    for r in rows:
        if r.get("resolution") != "1080p":
            continue
        median = r.get("median_ms")
        ok = isinstance(median, (int, float)) and median <= E9_BUDGET_MS_1080P
        verdicts[f"{r.get('model')}_{r.get('variant')}"] = {
            "mediana_ms": median,
            "budzet_ms": E9_BUDGET_MS_1080P,
            "w_budzecie": "tak" if ok else "nie",
        }
    for name, v in verdicts.items():
        lines.append(
            f"  budżet 1080p ≤ {E9_BUDGET_MS_1080P:.0f} ms, {name}: {v['w_budzecie']} "
            f"({v['mediana_ms']} ms)"
        )
    warnings = ["E9: wagi SCRFD tylko do badań niekomercyjnych (nie wdrażać bez licencji)"]
    cpu_rows = [r for r in rows if any("CUDA" not in p for p in r.get("providers", [])[:1])]
    if cpu_rows:
        warnings.append("E9: część sesji ORT nie użyła CUDA (wynik nie jest pomiarem GPU)")
    data = {"wiersze": rows, "budzet_1080p": verdicts, "wagi": weights}
    return StageSummary(lines, warnings, data)


HOOKS: dict[str, Callable[[Path, bool], StageSummary | None]] = {
    "E9": hook_e9,
    "E1": hook_e1,
    "E2": hook_e2,
    "E3": hook_e3,
    "E4": hook_e4,
    "E5": hook_e5,
    "E6": hook_e6,
    "E7": hook_e7,
    "E8": hook_e8,
}


def apply_stage_summary(out_dir: Path, stage_id: str, quick: bool, summary: StageSummary) -> None:
    """Zapisuje podsumowanie etapu i dopisuje łatki (alarmy) do rekordów kroków."""
    root = _stage_root(out_dir, stage_id, quick)
    write_json_atomic(
        root / "podsumowanie.json",
        {
            "etap": stage_id,
            "data": date.today().isoformat(),
            "linie": summary.lines,
            "ostrzezenia": summary.warnings,
            **summary.data,
        },
    )
    for step, patch in summary.patches.items():
        path = result_path(out_dir, stage_id, step, quick)
        record = _load_json(path)
        if record is None:
            continue
        record.update(patch)
        alarms = patch.get("alarmy")
        if alarms:
            meta = record.setdefault("meta", {})
            known = meta.setdefault("ostrzezenia", [])
            for alarm in alarms:
                text = "ALARM E1: " + str(alarm)
                if text not in known:
                    known.append(text)
        write_json_atomic(path, record)


def run_session(
    *,
    stages: list[Stage],
    out_dir: Path,
    workdir: Path,
    machine: str,
    quick: bool,
    force: bool,
    runner: Runner | None = None,
    sampler_samples: list[dict[str, float]] | None = None,
) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    workdir.mkdir(parents=True, exist_ok=True)
    session_log = out_dir / "session.log"
    freeze = ensure_pip_freeze(out_dir)
    commit, clean = git_info(_ROOT)
    smi = parse_nvidia_smi(nvidia_smi_text())
    versions = collect_versions()
    ctx = {"out_dir": out_dir, "workdir": workdir, "machine": machine}
    run = runner or (lambda argv, log_path: run_subprocess(argv, log_path))
    exit_code = 0
    for stage in stages:
        if stage.wymaga_cuda and stage.id != "E0":
            if not e0_ok(out_dir, False) and not e0_ok(out_dir, True):
                msg = (
                    f"{stage.id}: brak udanego E0 w {out_dir}. "
                    "Uruchom najpierw preflight. CUDA nie jest potwierdzone."
                )
                print(msg)
                log_line(session_log, msg)
                return 2
        print(f"\n=== {stage.id} {stage.nazwa} ===")
        rows: list[str] = []
        for step in steps_for_run(stage, quick):
            path = result_path(out_dir, stage.id, step.name, quick)
            if step.skip_reason:
                record = {
                    "status": "pominiety",
                    "powod": step.skip_reason,
                    "meta": collect_meta(
                        machine=machine,
                        requested=step.profil_zadany,
                        actual=None,
                        check="n/d",
                        samples_summary=summarize_samples([]),
                        profile="n/d",
                        warnings=[step.skip_reason],
                        commit=commit,
                        clean=clean,
                        freeze=freeze,
                        smi=smi,
                        versions=versions,
                        seconds=0.0,
                        returncode=0,
                        argv=step.argv,
                        quick=quick,
                        artifacts=[],
                    ),
                }
                write_json_atomic(path, record)
                line = f"[{stage.id}/{step.name}] POMINIETY | {step.skip_reason}"
                print(line)
                log_line(session_log, line)
                rows.append(line)
                continue
            blocked = [
                req
                for req in step.requires
                if not step_done(result_path(out_dir, stage.id, req, quick))
            ]
            if blocked:
                reason = "wymagany krok nie przeszedł: " + ", ".join(blocked)
                write_json_atomic(
                    path,
                    {
                        "status": "pominiety",
                        "powod": reason,
                        "etap": stage.id,
                        "krok": step.name,
                        "meta": collect_meta(
                            machine=machine,
                            requested=step.profil_zadany,
                            actual=None,
                            check="n/d",
                            samples_summary=summarize_samples([]),
                            profile="n/d",
                            warnings=[reason],
                            commit=commit,
                            clean=clean,
                            freeze=freeze,
                            smi=smi,
                            versions=versions,
                            seconds=0.0,
                            returncode=1,
                            argv=step.argv,
                            quick=quick,
                            artifacts=[],
                        ),
                    },
                )
                line = f"[{stage.id}/{step.name}] POMINIETY | {reason}"
                print(line)
                log_line(session_log, line)
                rows.append(line)
                exit_code = 1
                continue
            if step_done(path) and not force:
                line = f"[{stage.id}/{step.name}] POMINIETY (wznowienie)"
                print(line)
                log_line(session_log, line)
                rows.append(line)
                continue
            argv = list(step.argv_quick if quick and step.argv_quick else step.argv)
            log_path = path.with_suffix(".log")
            start_line = f"[{stage.id}/{step.name}] START (log: {log_path.name})"
            print(start_line, flush=True)
            log_line(session_log, start_line)
            if step.kind == "builtin" and step.builtin:
                outcome = BUILTINS[step.builtin](step, ctx)
                log_path.parent.mkdir(parents=True, exist_ok=True)
                log_text = outcome.stdout + outcome.stderr
                log_path.write_text(log_text, encoding="utf-8", newline="\n")
            else:
                outcome = run(argv, log_path)
            if sampler_samples is not None:
                outcome.samples = sampler_samples
            actual = parse_actual_profile(outcome.stdout)
            samples_summary = summarize_samples(outcome.samples)
            check = (
                "n/d"
                if step.profil_zadany in {"n/d", "nd"}
                else cross_check(actual, samples_summary)
            )
            profile, warnings = decide_profile(step.profil_zadany, actual, check)
            status = "ok" if outcome.returncode == 0 else "blad"
            if step.wymaga_profilu_gpu and profile != "gpu":
                status = "blad"
                warnings.append("profil faktyczny nie jest gpu")
            record = {
                "status": status,
                "etap": stage.id,
                "krok": step.name,
                "meta": collect_meta(
                    machine=machine,
                    requested=step.profil_zadany,
                    actual=actual,
                    check=check,
                    samples_summary=samples_summary,
                    profile=profile,
                    warnings=warnings,
                    commit=commit,
                    clean=clean,
                    freeze=freeze,
                    smi=smi,
                    versions=versions,
                    seconds=outcome.seconds,
                    returncode=outcome.returncode,
                    argv=argv,
                    quick=quick,
                    artifacts=step.artifacts,
                ),
            }
            if outcome.extra:
                record.update(outcome.extra)
            write_json_atomic(path, record)
            line = summary_line(stage.id, step.name, record)
            print(line)
            if warnings:
                print("  ostrzeżenia: " + "; ".join(warnings))
            if outcome.returncode != 0:  # czytelny powód porażki bez zaglądania w log
                lines = [ln for ln in outcome.stdout.splitlines() if ln.strip()]
                for ln in lines if stage.id == "E0" else lines[-6:]:
                    print("  | " + ln)
            log_line(session_log, line)
            rows.append(line)
            step_hook = HOOKS.get(stage.id)
            partial = step_hook(out_dir, quick) if step_hook else None
            if partial is not None:  # wynik etapu zapisany od razu po każdym kroku
                apply_stage_summary(out_dir, stage.id, quick, partial)
            if status != "ok":
                exit_code = 1
        if stage.id == "E0" and exit_code != 0:
            print("E0 nie przeszedł. Dalsze etapy wymagające CUDA nie ruszą.")
            print("\n".join(rows))
            return 1
        hook = HOOKS.get(stage.id)
        summary = hook(out_dir, quick) if hook else None
        if summary is not None:
            apply_stage_summary(out_dir, stage.id, quick, summary)
            for text in [*summary.lines, *summary.warnings]:
                print(text)
                log_line(session_log, text)
        print("\n".join(rows))
    return exit_code


def parse_stage_list(text: str | None) -> list[str] | None:
    if not text:
        return None
    return [part.strip() for part in text.split(",") if part.strip()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        nargs="?",
        default="run",
        help="run (domyślnie), plan (= --dry-run) albo E0…E9",
    )
    parser.add_argument("--only", help="Lista etapów, np. E0,E1")
    parser.add_argument("--skip", help="Etapy do pominięcia")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--machine", default="rtx3060ti")
    parser.add_argument("--workdir", type=Path, default=_ROOT / "data" / "tmp" / "rtx_session")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    command = args.command
    only = parse_stage_list(args.only)
    if command.upper() in STAGE_IDS:
        only = [command.upper()]
        command = "run"
    dry = args.dry_run or command == "plan"
    if command not in {"run", "plan"} and command.upper() not in STAGE_IDS:
        print(f"Nieznane polecenie {command}. Użyj run, plan albo E0…E9.", file=sys.stderr)
        return 2
    out_dir = args.out_dir or (
        _ROOT / "docs" / "pomiary" / "rtx_session" / date.today().isoformat()
    )
    stages = select_stages(
        build_stages(out_dir, args.workdir, args.machine, args.quick),
        only,
        parse_stage_list(args.skip),
    )
    if dry:
        return dry_run(stages, out_dir, args.workdir, args.quick, args.force)
    return run_session(
        stages=stages,
        out_dir=out_dir,
        workdir=args.workdir,
        machine=args.machine,
        quick=args.quick,
        force=args.force,
    )


if __name__ == "__main__":
    raise SystemExit(main())
