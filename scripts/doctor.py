#!/usr/bin/env python3
"""Preflight: sprawdza, czy środowisko nadaje się do uruchomienia projektu.

    python scripts/doctor.py [--profile dev|gpu]

Profil domyślnie z `APP_PROFILE` (inaczej `dev`). Każda pozycja to OK, BRAK (krytyczne) albo
UWAGA (niekrytyczne), a przy BRAK/UWAGA wypisywana jest dokładna komenda naprawy.
Kod wyjścia: 0 = nic krytycznego nie brakuje, 1 = jest co najmniej jeden BRAK.
Skrypt nie ładuje ciężkich bibliotek (poza `onnxruntime`, by odczytać dostawców).
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata as md
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
MIN_PYTHON = (3, 11)

# extra -> (moduł importu, pakiet pip do komunikatu)
EXTRA_IMPORTS: dict[str, tuple[tuple[str, str], ...]] = {
    "(rdzeń)": (
        ("yaml", "pyyaml"),
        ("cryptography", "cryptography"),
        ("pyotp", "pyotp"),
        ("fastapi", "fastapi"),
        ("pydantic", "pydantic"),
        ("uvicorn", "uvicorn"),
        ("multipart", "python-multipart"),
        ("numpy", "numpy"),
    ),
    "vision": (("cv2", "opencv-python-headless"),),
    "audio": (
        ("faster_whisper", "faster-whisper"),
        ("ctranslate2", "ctranslate2"),
        ("huggingface_hub", "huggingface_hub"),
    ),
    "plates": (("open_image_models", "open-image-models"),),
    "dev": (
        ("pytest", "pytest"),
        ("ruff", "ruff"),
        ("mypy", "mypy"),
        ("httpx", "httpx"),
    ),
}
PLATES_FALLBACK = {
    "dev": "models/yolo-v9-t-640-license-plates-end2end.onnx",
    "gpu": "models/yolo-v9-s-608-license-plates-end2end.onnx",
}
WHISPER_SIZE = {"dev": "base", "gpu": "small"}
OK, BRAK, UWAGA = "OK", "BRAK", "UWAGA"


@dataclass
class Check:
    status: str
    name: str
    detail: str = ""
    fix: str = ""


def _installed(dist: str) -> bool:
    try:
        md.version(dist)
    except md.PackageNotFoundError:
        return False
    return True


def check_venv() -> list[Check]:
    in_venv = sys.prefix != sys.base_prefix
    if not in_venv:
        return [
            Check(
                BRAK,
                "interpreter z .venv",
                f"działa globalny Python ({sys.prefix})",
                r"python -m venv .venv ; .\.venv\Scripts\Activate.ps1",
            )
        ]
    if Path(sys.prefix).resolve() != (ROOT / ".venv").resolve():
        return [
            Check(
                UWAGA,
                "interpreter z .venv",
                f"venv jest poza {ROOT / '.venv'} ({sys.prefix})",
                r"python -m venv .venv ; .\.venv\Scripts\Activate.ps1",
            )
        ]
    return [Check(OK, "interpreter z .venv", sys.prefix)]


def check_python() -> list[Check]:
    v = sys.version_info
    got = f"{v.major}.{v.minor}.{v.micro}"
    if (v.major, v.minor) < MIN_PYTHON:
        return [
            Check(
                BRAK,
                "wersja Pythona",
                f"{got}, wymagane >= {MIN_PYTHON[0]}.{MIN_PYTHON[1]}",
                r"py -3.13 -m venv .venv --clear   # albo inna wersja >= 3.11",
            )
        ]
    return [Check(OK, "wersja Pythona", got)]


def check_imports(profile: str) -> list[Check]:
    out: list[Check] = []
    runtime = "gpu" if profile == "gpu" else "cpu"
    for extra, mods in EXTRA_IMPORTS.items():
        missing = [pip for mod, pip in mods if importlib.util.find_spec(mod) is None]
        label = f"importy extra {extra}"
        if not missing:
            out.append(Check(OK, label))
            continue
        extras = "dev,vision,audio,plates," + runtime
        out.append(
            Check(
                BRAK,
                label,
                "brak: " + ", ".join(missing),
                f'pip install -e ".[{extras}]"',
            )
        )
    return out


def check_ffmpeg() -> list[Check]:
    out: list[Check] = []
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        if path:
            out.append(Check(OK, tool, path))
        else:
            out.append(
                Check(
                    BRAK,
                    tool,
                    "nie ma na PATH",
                    "winget install Gyan.FFmpeg   # potem otwórz nowe okno PowerShell",
                )
            )
    return out


def _vision_paths(profile: str) -> dict[str, Path]:
    """Ścieżki modeli wideo z konfiguracji (domyślne z `vision.settings`, nadpisane profilem)."""
    paths = {
        "model twarzy (YuNet)": "models/face_detection_yunet_2023mar.onnx",
        "model tekstu (PP-OCRv3 DB)": "models/text_detection_en_ppocrv3_2023may.onnx",
        "model tablic": "",
    }
    try:
        import yaml

        cfg = yaml.safe_load((ROOT / "config" / "profiles.yaml").read_text(encoding="utf-8"))
    except ImportError:  # brak pyyaml: raportuje to już sprawdzenie importów; tu domyślne ścieżki
        cfg = {
            "dev": {"vision": {"plate_model_path": PLATES_FALLBACK["dev"]}},
            "gpu": {"vision": {"plate_model_path": PLATES_FALLBACK["gpu"]}},
        }
    vision = (cfg.get(profile) or {}).get("vision") or {}
    paths["model twarzy (YuNet)"] = vision.get("face_model_path", paths["model twarzy (YuNet)"])
    paths["model tekstu (PP-OCRv3 DB)"] = vision.get(
        "text_model_path", paths["model tekstu (PP-OCRv3 DB)"]
    )
    paths["model tablic"] = vision.get("plate_model_path", "")
    return {k: ROOT / v for k, v in paths.items() if v}


def check_models(profile: str) -> list[Check]:
    fix = f"python scripts/download_models.py --profile {profile}"
    out: list[Check] = []
    models_dir = ROOT / "models"
    if not models_dir.is_dir():
        out.append(Check(BRAK, "katalog models/", f"brak {models_dir}", fix))
    for name, path in _vision_paths(profile).items():
        if path.is_file() and path.stat().st_size > 0:
            out.append(Check(OK, name, path.name))
        else:
            out.append(Check(BRAK, name, f"brak {path}", fix))
    size = WHISPER_SIZE[profile]
    snaps = list(models_dir.glob(f"models--Systran--faster-whisper-{size}/snapshots/*/model.bin"))
    label = f"Whisper {size}"
    if snaps:
        out.append(Check(OK, label, snaps[0].parent.name[:8]))
    else:
        out.append(Check(BRAK, label, f"brak w {models_dir}", fix))
    env_dir = os.environ.get("ANON_AUDIO_MODEL_DIR")
    if not env_dir and models_dir.is_dir():
        out.append(Check(OK, "ANON_AUDIO_MODEL_DIR", f"nie ustawiona; domyślnie {models_dir}"))
    elif env_dir and Path(env_dir).resolve() == models_dir.resolve():
        out.append(Check(OK, "ANON_AUDIO_MODEL_DIR", env_dir))
    elif env_dir:
        out.append(
            Check(
                UWAGA,
                "ANON_AUDIO_MODEL_DIR",
                f"ustawiona na {env_dir!r}, repo ma {models_dir}",
                f"$env:ANON_AUDIO_MODEL_DIR = '{models_dir}'",
            )
        )
    return out


ENCODING_EXTS = {".md", ".py", ".yaml", ".yml", ".json", ".js", ".html", ".css"}
ENCODING_SKIP = {"data", "models", ".venv", "venv", "node_modules", "__pycache__"}


def check_encoding() -> list[Check]:
    """Wszystkie pliki tekstowe repo muszą być poprawnym UTF-8 bez BOM."""
    bad: list[str] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        rel = Path(dirpath).relative_to(ROOT)
        dirnames[:] = [
            d
            for d in dirnames
            if d not in ENCODING_SKIP
            and not d.startswith(".")
            and (rel / d).as_posix() != "packs/out"
        ]
        for name in filenames:
            if Path(name).suffix.lower() not in ENCODING_EXTS:
                continue
            data = (Path(dirpath) / name).read_bytes()
            label = (rel / name).as_posix()
            if data.startswith(b"\xef\xbb\xbf"):
                bad.append(f"{label} (BOM)")
                continue
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                bad.append(f"{label} (nie UTF-8)")
    if bad:
        return [
            Check(
                BRAK,
                "kodowanie UTF-8 bez BOM",
                "\n".join(sorted(bad)),
                "zapisz jako UTF-8 bez BOM (Python: encoding='utf-8', newline='\\n')",
            )
        ]
    return [Check(OK, "kodowanie UTF-8 bez BOM", "wszystkie pliki tekstowe")]


def check_onnxruntime(profile: str) -> list[Check]:
    cpu, gpu = _installed("onnxruntime"), _installed("onnxruntime-gpu")
    out: list[Check] = []
    if cpu and gpu:
        out.append(
            Check(
                BRAK,
                "onnxruntime vs onnxruntime-gpu",
                "oba pakiety naraz (psują się wzajemnie)",
                "pip uninstall -y onnxruntime onnxruntime-gpu ; "
                + (
                    "pip install onnxruntime-gpu==1.32.0"
                    if profile == "gpu"
                    else "pip install onnxruntime==1.32.0"
                ),
            )
        )
    elif not cpu and not gpu:
        want = "onnxruntime-gpu" if profile == "gpu" else "onnxruntime"
        out.append(Check(BRAK, "onnxruntime", "nie zainstalowany", f"pip install {want}==1.32.0"))
        return out
    else:
        out.append(Check(OK, "onnxruntime vs onnxruntime-gpu", "onnxruntime-gpu" if gpu else "cpu"))
    try:
        ort = importlib.import_module("onnxruntime")
        providers = list(ort.get_available_providers())
    except Exception as exc:  # noqa: BLE001 - uszkodzona instalacja = BRAK
        out.append(
            Check(
                BRAK,
                "dostawcy onnxruntime",
                f"import się nie udał ({type(exc).__name__})",
                "pip uninstall -y onnxruntime onnxruntime-gpu ; "
                'pip install -e ".[' + ("gpu" if profile == "gpu" else "cpu") + ']"',
            )
        )
        return out
    detail = ", ".join(providers)
    if profile == "gpu":
        if "CUDAExecutionProvider" in providers:
            out.append(Check(OK, "dostawcy onnxruntime (gpu)", detail))
        else:
            out.append(
                Check(
                    BRAK,
                    "dostawcy onnxruntime (gpu)",
                    f"brak CUDAExecutionProvider: {detail}",
                    "pip uninstall -y onnxruntime ; "
                    "pip install --force-reinstall --no-deps onnxruntime-gpu==1.32.0 "
                    "# i sterownik NVIDIA + CUDA 12 / cuDNN 9",
                )
            )
    elif "CPUExecutionProvider" in providers:
        out.append(Check(OK, "dostawcy onnxruntime (cpu)", detail))
    else:
        out.append(Check(BRAK, "dostawcy onnxruntime (cpu)", detail, 'pip install -e ".[cpu]"'))
    return out


def _git(args: list[str]) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(  # noqa: S603, S607 (stałe argumenty)
            ["git", *args],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None


def _check_one_dir(
    label: str,
    path: Path,
    env_name: str,
    *,
    create: bool,
    tracked_ok: bool = False,
    probe: str = "x",
) -> list[Check]:
    """Zapisywalny, wolne miejsce, poza plikami śledzonymi przez git."""
    from core.datadir import MIN_FREE_BYTES, free_bytes

    name = f"{label} ({env_name})"
    out: list[Check] = []
    try:
        if create:
            path.mkdir(parents=True, exist_ok=True)
        elif not path.is_dir():
            return [
                Check(
                    UWAGA, name, f"{path} jeszcze nie istnieje", "zostanie utworzony przy starcie"
                )
            ]
        with tempfile.NamedTemporaryFile(dir=path, prefix=".doctor-", delete=True):
            pass
        out.append(Check(OK, f"{name}: zapis", str(path)))
    except OSError as exc:
        return [
            Check(
                BRAK,
                f"{name}: zapis",
                f"{path}: {type(exc).__name__}",
                f"ustaw {env_name} na zapisywalny katalog",
            )
        ]
    free = free_bytes(path)
    free_gb = free / 1024**3
    if free < MIN_FREE_BYTES:
        out.append(
            Check(UWAGA, f"{name}: wolne miejsce", f"{free_gb:.2f} GB", "zwolnij miejsce na dysku")
        )
    else:
        out.append(Check(OK, f"{name}: wolne miejsce", f"{free_gb:.1f} GB"))
    try:
        relative = path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        out.append(Check(OK, f"{name}: poza repozytorium", "katalog leży poza repo"))
        return out
    tracked = None if tracked_ok else _git(["ls-files", "--", relative])
    if tracked_ok:  # katalog współdzielony z plikami repo (np. data/): liczy się tylko ignorowanie
        tracked = subprocess.CompletedProcess([], 0, stdout="")
    if tracked is None or tracked.returncode != 0:
        out.append(
            Check(UWAGA, f"{name}: pliki śledzone", "git niedostępny, pominięto sprawdzenie")
        )
    elif tracked.stdout.strip():
        out.append(
            Check(
                BRAK,
                f"{name}: pliki śledzone",
                "katalog zawiera pliki śledzone przez git",
                f"git rm -r --cached {relative}",
            )
        )
    else:
        ignored = _git(["check-ignore", "-q", "--", f"{relative}/{probe}"])
        if ignored is not None and ignored.returncode == 0:
            out.append(Check(OK, f"{name}: poza śledzonymi", "w repo, ale w .gitignore"))
        else:
            out.append(
                Check(
                    UWAGA,
                    f"{name}: poza śledzonymi",
                    "w repo i nie w .gitignore",
                    f"dopisz {relative}/ do .gitignore",
                )
            )
    return out


def check_data_dirs(profile: str) -> list[Check]:
    """Katalog danych zadań i magazyn bezpieczeństwa: osobne, zapisywalne, bez śladów w git."""
    sys.path.insert(0, str(ROOT / "src"))
    from core import datadir

    data = datadir.job_data_dir()
    security = datadir.security_data_dir()
    out = _check_one_dir("katalog danych zadań", data, datadir.ENV_DATA_DIR, create=True)
    if security is None:
        out.append(
            Check(
                UWAGA,
                f"magazyn bezpieczeństwa ({datadir.ENV_SECURITY_DIR})",
                "nie ustawiony",
                f"ustaw {datadir.ENV_SECURITY_DIR} (np. storage)",
            )
        )
    else:
        out += _check_one_dir(
            "magazyn bezpieczeństwa", security, datadir.ENV_SECURITY_DIR, create=True
        )
    try:
        datadir.check_separation(data, security)
        out.append(Check(OK, "katalogi zadań i bezpieczeństwa są rozdzielone"))
    except datadir.DataDirError as exc:
        out.append(Check(BRAK, "rozdzielenie katalogów", str(exc), "wskaż osobne katalogi"))
    try:
        from core.config import load_profile

        temp = load_profile(profile).data_dir
        temp = temp if temp.is_absolute() else ROOT / temp
        out += _check_one_dir(
            "pliki tymczasowe pipeline",
            temp.resolve(),
            "data_dir z profilu",
            create=True,
            tracked_ok=True,
            probe="job-probe/x",
        )
    except Exception as exc:  # profil niepoprawny: osobny błąd, nie przerywamy doctora
        out.append(
            Check(BRAK, "data_dir z profilu", type(exc).__name__, "popraw config/profiles.yaml")
        )
    return out


def run_checks(profile: str) -> list[Check]:
    checks = check_venv() + check_python() + check_imports(profile)
    checks += check_ffmpeg() + check_onnxruntime(profile) + check_models(profile)
    checks += check_encoding() + check_data_dirs(profile)
    return checks


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--profile", choices=sorted(WHISPER_SIZE), default=None)
    args = ap.parse_args(argv)
    profile = args.profile or os.environ.get("APP_PROFILE") or "dev"
    from measure_common import emit_actual_profile, install_probes

    install_probes()
    emit_actual_profile(profile)
    if profile not in WHISPER_SIZE:
        print(f"Nieznany profil APP_PROFILE={profile!r}; użyj dev albo gpu.", file=sys.stderr)
        return 2
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    print(f"doctor: profil {profile}, katalog {ROOT}\n")
    checks = run_checks(profile)
    for c in checks:
        print(f"[{c.status:<5}] {c.name}" + (f": {c.detail}" if c.detail else ""))
        # W sesji RTX instalację ORT diagnozuje wyłącznie krok cuda_sesje.
        if c.fix and not (os.environ.get("RTX_SESSION") == "1" and "onnxruntime" in c.name):
            print(f"        napraw: {c.fix}")
    broken = [c for c in checks if c.status == BRAK]
    warned = [c for c in checks if c.status == UWAGA]
    print(f"\nPodsumowanie: {len(broken)} BRAK, {len(warned)} UWAGA, {len(checks)} sprawdzeń.")
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
