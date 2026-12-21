"""Wspólne narzędzia skryptów pomiarowych: DLL NVIDIA, sondy profilu, fragment ffmpeg.

    from measure_common import install_probes, emit_actual_profile, register_nvidia_dlls

Sondy (`install_probes`) trzeba założyć PRZED importem `src`, żeby złapać sesje ORT
i konstruktor ``WhisperModel``. Na końcu procesu ``emit_actual_profile`` wypisuje jedną
linię ``ACTUAL_PROFILE {json}`` bez ścieżek i bez treści użytkownika.
"""

from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
_SRC = _ROOT / "src"

_PROBES_INSTALLED = False
_EMIT_REGISTERED = False
_REQUESTED = "nieznany"
_ORT: dict[str, list[str]] = {}
_CT2: dict[str, Any] = {
    "device": None,
    "compute_type": None,
    "cuda_device_count": None,
}


_REGISTERED_DLL_DIRS: set[str] = set()


def register_nvidia_dlls() -> list[str]:
    """Dodaje katalogi DLL z pakietów ``nvidia-*`` (pip) do PATH i ścieżek ładowania (Windows).

    Bez tego onnxruntime-gpu i ctranslate2 nie znajdują cublas/cudnn i spadają na CPU albo
    kończą się błędem. PATH dziedziczą procesy robocze. Idempotentne: wielokrotne wywołanie
    nie powiela wpisów w ``PATH`` (limit 32767 znaków na Windows).
    """
    added: list[str] = []
    for base in sys.path:
        root = Path(base) / "nvidia"
        if not root.is_dir():
            continue
        for dll in root.glob("**/bin/**/*.dll"):
            folder = str(dll.parent)
            if folder not in added:
                added.append(folder)
    current_path = os.environ.get("PATH", "")
    existing = {os.path.normcase(p) for p in current_path.split(os.pathsep) if p}
    to_prepend: list[str] = []
    for folder in added:
        key = os.path.normcase(folder)
        if key not in existing:
            to_prepend.append(folder)
            existing.add(key)
        if hasattr(os, "add_dll_directory") and key not in _REGISTERED_DLL_DIRS:
            os.add_dll_directory(folder)
            _REGISTERED_DLL_DIRS.add(key)
    if to_prepend:
        prefix = os.pathsep.join(to_prepend)
        os.environ["PATH"] = prefix + (os.pathsep + current_path if current_path else "")
    return added


def _model_name(path_or_bytes: Any) -> str:
    if isinstance(path_or_bytes, (bytes, bytearray)):
        return "bytes"
    try:
        return Path(str(path_or_bytes)).name
    except (OSError, ValueError):
        return "nieznany"


def _record_session(path_or_bytes: Any, session: Any) -> None:
    name = _model_name(path_or_bytes)
    try:
        providers = [str(p) for p in session.get_providers()]
    except Exception:  # noqa: BLE001 - sonda nie może przerwać pomiaru
        providers = []
    _ORT[name] = providers


def _wrap_inference_session(ort_mod: Any) -> None:
    orig = getattr(ort_mod, "InferenceSession", None)
    if orig is None or getattr(orig, "_rtx_probe", False):
        return

    try:

        class ProbedSession(orig):  # type: ignore[misc,valid-type]
            _rtx_probe = True

            def __init__(self, path_or_bytes: Any, *args: Any, **kwargs: Any) -> None:
                super().__init__(path_or_bytes, *args, **kwargs)
                _record_session(path_or_bytes, self)

        ort_mod.InferenceSession = ProbedSession
    except (TypeError, AttributeError):
        # ATRAPA: gdy klasy nie da się dziedziczyć, owijamy konstruktor.
        def _factory(path_or_bytes: Any, *args: Any, **kwargs: Any) -> Any:
            session = orig(path_or_bytes, *args, **kwargs)
            _record_session(path_or_bytes, session)
            return session

        _factory._rtx_probe = True  # type: ignore[attr-defined]
        ort_mod.InferenceSession = _factory


def _wrap_whisper(fw_mod: Any) -> None:
    orig = getattr(fw_mod, "WhisperModel", None)
    if orig is None or getattr(orig, "_rtx_probe", False):
        return

    try:

        class ProbedWhisper(orig):  # type: ignore[misc,valid-type]
            _rtx_probe = True

            def __init__(self, *args: Any, **kwargs: Any) -> None:
                super().__init__(*args, **kwargs)
                device = kwargs.get("device")
                compute = kwargs.get("compute_type")
                if device is None and len(args) >= 2:
                    device = args[1]
                _CT2["device"] = str(device) if device is not None else _read_whisper_device(self)
                _CT2["compute_type"] = str(compute) if compute is not None else None
                actual = _read_whisper_device(self)
                if actual:
                    _CT2["device"] = actual

        fw_mod.WhisperModel = ProbedWhisper
    except (TypeError, AttributeError):

        def _factory(*args: Any, **kwargs: Any) -> Any:
            model = orig(*args, **kwargs)
            device = kwargs.get("device")
            compute = kwargs.get("compute_type")
            _CT2["device"] = str(device) if device is not None else _read_whisper_device(model)
            _CT2["compute_type"] = str(compute) if compute is not None else None
            actual = _read_whisper_device(model)
            if actual:
                _CT2["device"] = actual
            return model

        _factory._rtx_probe = True  # type: ignore[attr-defined]
        fw_mod.WhisperModel = _factory


def _read_whisper_device(model: Any) -> str | None:
    for attr in ("device",):
        value = getattr(model, attr, None)
        if isinstance(value, str) and value:
            return value
    inner = getattr(model, "model", None)
    value = getattr(inner, "device", None)
    if isinstance(value, str) and value:
        return value
    return None


def install_probes() -> None:
    """Owija ``onnxruntime.InferenceSession`` i ``faster_whisper.WhisperModel`` (raz)."""
    global _PROBES_INSTALLED
    if str(_SRC) not in sys.path:
        sys.path.insert(0, str(_SRC))
    register_nvidia_dlls()
    try:
        import onnxruntime as ort

        _wrap_inference_session(ort)
    except ImportError:
        pass
    try:
        import faster_whisper

        _wrap_whisper(faster_whisper)
    except ImportError:
        pass
    _PROBES_INSTALLED = True


def _cuda_count() -> int | None:
    try:
        import ctranslate2

        return int(ctranslate2.get_cuda_device_count())
    except Exception:  # noqa: BLE001
        return None


def _versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {
        "onnxruntime": None,
        "ctranslate2": None,
        "python": sys.version.split()[0],
    }
    try:
        import onnxruntime as ort

        versions["onnxruntime"] = str(getattr(ort, "__version__", None))
    except ImportError:
        pass
    try:
        import ctranslate2

        versions["ctranslate2"] = str(getattr(ctranslate2, "__version__", None))
    except ImportError:
        pass
    return versions


def _is_aux_cpu_session(model_name: str) -> bool:
    """Pomocnicze sesje CPU (np. Silero VAD z faster-whisper) nie oznaczają fallbacku GPU."""
    return model_name.lower().startswith("silero_vad")


def _device_label() -> str:
    devices: set[str] = set()
    for name, providers in _ORT.items():
        if _is_aux_cpu_session(name):
            continue
        if providers and providers[0] == "CUDAExecutionProvider":
            devices.add("cuda")
        elif providers:
            devices.add("cpu")
    ct2_dev = _CT2.get("device")
    if isinstance(ct2_dev, str) and ct2_dev:
        devices.add("cuda" if ct2_dev == "cuda" else "cpu")
    if not devices:
        return "brak"
    if devices == {"cuda"}:
        return "cuda"
    if devices == {"cpu"}:
        return "cpu"
    return "mieszane"


def actual_profile_payload(requested: str | None = None) -> dict[str, Any]:
    """Słownik linii ACTUAL_PROFILE (bez ścieżek)."""
    _CT2["cuda_device_count"] = _cuda_count()
    return {
        "zadany": requested if requested is not None else _REQUESTED,
        "urzadzenie": _device_label(),
        "ort": dict(_ORT),
        "ctranslate2": {
            "device": _CT2.get("device"),
            "compute_type": _CT2.get("compute_type"),
            "cuda_device_count": _CT2.get("cuda_device_count"),
        },
        "wersje": _versions(),
    }


def emit_actual_profile(requested: str = "nieznany") -> None:
    """Rejestruje ``atexit`` z linią ``ACTUAL_PROFILE`` (ostatnie wywołanie ustawia ``zadany``)."""
    global _EMIT_REGISTERED, _REQUESTED
    _REQUESTED = requested
    if _EMIT_REGISTERED:
        return
    _EMIT_REGISTERED = True

    def _emit() -> None:
        payload = actual_profile_payload(_REQUESTED)
        line = "ACTUAL_PROFILE " + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        print(line, flush=True)

    atexit.register(_emit)


class PeakVram:
    """Szczytowe zużycie VRAM (MB, cała karta) w bloku ``with``; próbkowanie wątkiem przez pynvml.

    Bez pynvml albo bez karty ``peak_mb`` i ``delta_mb`` są ``None`` (nigdy zgadywane).
    """

    def __init__(self, interval_s: float = 0.05) -> None:
        self.interval_s = interval_s
        self.start_mb: float | None = None
        self.peak_mb: float | None = None
        self._handle: Any = None
        self._nvml: Any = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def delta_mb(self) -> float | None:
        if self.start_mb is None or self.peak_mb is None:
            return None
        return max(0.0, self.peak_mb - self.start_mb)

    def _read(self) -> float | None:
        if self._nvml is None:
            return None
        try:
            return float(self._nvml.nvmlDeviceGetMemoryInfo(self._handle).used) / 1024**2
        except Exception:  # noqa: BLE001
            return None

    def _loop(self) -> None:
        while not self._stop.wait(self.interval_s):
            self._update()

    def _update(self) -> None:
        value = self._read()
        if value is not None and (self.peak_mb is None or value > self.peak_mb):
            self.peak_mb = value

    def __enter__(self) -> PeakVram:
        try:
            import pynvml  # type: ignore[import-not-found,unused-ignore]

            pynvml.nvmlInit()
            self._handle = pynvml.nvmlDeviceGetHandleByIndex(0)
            self._nvml = pynvml
        except Exception:  # noqa: BLE001
            self._nvml = None
            return self
        self.start_mb = self._read()
        self.peak_mb = self.start_mb
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        self._update()


def percentile(values: list[float], q: float) -> float | None:
    """Percentyl (interpolacja liniowa, q w 0..100); ``None`` dla pustej listy."""
    if not values:
        return None
    ordered = sorted(values)
    pos = (len(ordered) - 1) * q / 100.0
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def make_clip(
    source: Path,
    start: float,
    seconds: float,
    height: int | None,
    workdir: Path,
) -> Path:
    """Wycina fragment i (opcjonalnie) skaluje wysokość przez ffmpeg. Zwraca ścieżkę MP4."""
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise RuntimeError("Nie znaleziono ffmpeg na PATH.")
    workdir.mkdir(parents=True, exist_ok=True)
    tag = f"{source.stem}_{int(start)}s_{int(seconds)}s"
    if height is not None:
        tag += f"_{height}p"
    dest = workdir / f"{tag}.mp4"
    command = [
        executable,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        str(start),
        "-i",
        str(source),
        "-t",
        str(seconds),
    ]
    if height is not None:
        command += ["-vf", f"scale=-2:{int(height)}"]
    command += [
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-c:a",
        "aac",
        "-ac",
        "2",
        str(dest),
    ]
    done = subprocess.run(
        command,
        capture_output=True,
        check=False,
        timeout=600,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if done.returncode != 0 or not dest.is_file():
        raise RuntimeError("Nie udało się przygotować fragmentu ffmpeg.")
    return dest


def loop_audio(source: Path, minutes: float, workdir: Path) -> Path:
    """Zapętla nagranie ffmpeg ``-stream_loop`` do zadanej długości w minutach (WAV/MP3)."""
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise RuntimeError("Nie znaleziono ffmpeg na PATH.")
    workdir.mkdir(parents=True, exist_ok=True)
    seconds = max(1.0, float(minutes) * 60.0)
    suffix = source.suffix.lower()
    if suffix in {".wav", ".mp3"}:
        dest = workdir / f"{source.stem}_loop_{int(minutes)}min{suffix}"
        command = [
            executable,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-stream_loop",
            "-1",
            "-i",
            str(source),
            "-t",
            str(seconds),
            "-c",
            "copy",
            str(dest),
        ]
        done = subprocess.run(
            command,
            capture_output=True,
            check=False,
            timeout=600,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if done.returncode == 0 and dest.is_file():
            return dest
    dest = workdir / f"{source.stem}_loop_{int(minutes)}min.wav"
    command = [
        executable,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-stream_loop",
        "-1",
        "-i",
        str(source),
        "-t",
        str(seconds),
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        str(dest),
    ]
    done = subprocess.run(
        command,
        capture_output=True,
        check=False,
        timeout=600,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if done.returncode != 0 or not dest.is_file():
        raise RuntimeError("Nie udało się zapętlić nagrania ffmpeg.")
    return dest
