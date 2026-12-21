#!/usr/bin/env python3
"""E0: wymusza CUDA w sesji każdego modelu ONNX i sprawdza ctranslate2.

    python scripts/rtx_preflight.py

Dla twarzy, tablic i tekstu tworzy ``InferenceSession`` z
``providers=['CUDAExecutionProvider','CPUExecutionProvider']``, wymaga
``session.get_providers()[0] == 'CUDAExecutionProvider'`` i wykonuje jedno wnioskowanie.
Brak CUDA kończy się kodem != 0. Instalację ORT sugerujemy tylko przy braku dostawcy CUDA.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))
sys.path.insert(0, str(_ROOT / "scripts"))

from measure_common import (  # noqa: E402
    emit_actual_profile,
    install_probes,
    register_nvidia_dlls,
)

register_nvidia_dlls()
install_probes()

CUDA_FIX = (
    "napraw: usuń oba warianty ORT i wybierz tylko jeden stos CUDA:\n"
    "pip uninstall -y onnxruntime onnxruntime-gpu\n"
    'CUDA 12: pip install "onnxruntime-gpu[cuda,cudnn]<1.27"\n'
    'CUDA 13 (wymaga obsługi CUDA 13 przez sterownik): pip install "onnxruntime-gpu[cuda,cudnn]"\n'
    "Dla CTranslate2 przy CUDA 13: pip install nvidia-cublas-cu12 nvidia-cudnn-cu12\n"
    "Potem nie uruchamiaj pip install -e ani nie instaluj faster-whisper: "
    "mogą przywrócić zwykły onnxruntime."
)
PROVIDERS = ["CUDAExecutionProvider", "CPUExecutionProvider"]


def _fail(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


def _shape(session: Any) -> tuple[list[int], str]:
    inp = session.get_inputs()[0]
    dims: list[int] = []
    for dim in inp.shape:
        if isinstance(dim, int) and dim > 0:
            dims.append(dim)
        else:
            dims.append(1 if not dims else 640)
    if not dims:
        dims = [1, 3, 640, 640]
    return dims, str(inp.name)


def check_model(kind: str, path: Path) -> dict[str, Any]:
    import numpy as np
    import onnxruntime as ort

    if not path.is_file():
        raise RuntimeError(f"Brak modelu {kind}: {path.name}")
    try:
        session = ort.InferenceSession(str(path), providers=PROVIDERS)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"{kind}: nie utworzono sesji CUDA ({type(exc).__name__}).") from exc
    providers = list(session.get_providers())
    if not providers or providers[0] != "CUDAExecutionProvider":
        got = providers[0] if providers else "brak"
        raise RuntimeError(
            f"{kind}: sesja bez CUDA (get_providers()[0]={got}). To nie jest wynik GPU."
        )
    dims, name = _shape(session)
    blob = np.zeros(dims, dtype=np.float32)
    session.run(None, {name: blob})
    return {"model": path.name, "providers": providers, "wnioskowanie": "ok"}


def check_ctranslate2() -> dict[str, Any]:
    try:
        import ctranslate2
    except ImportError as exc:
        raise RuntimeError("Brak pakietu ctranslate2.") from exc
    count = int(ctranslate2.get_cuda_device_count())
    if count <= 0:
        raise RuntimeError("ctranslate2.get_cuda_device_count() == 0 (brak CUDA).")
    return {"cuda_device_count": count, "wersja": getattr(ctranslate2, "__version__", None)}


def run_checks() -> dict[str, Any]:
    from vision.settings import load_vision_settings

    settings = load_vision_settings("gpu")
    models = {
        "twarze": settings.face_model_path,
        "tablice": settings.plate_model_path,
        "tekst": settings.text_model_path,
    }
    wyniki = {kind: check_model(kind, path) for kind, path in models.items()}
    wyniki["ctranslate2"] = check_ctranslate2()
    return {"ok": True, "modele": wyniki}


def main(argv: list[str] | None = None) -> int:
    del argv
    emit_actual_profile("gpu")
    try:
        try:
            import onnxruntime as ort
        except ModuleNotFoundError as exc:
            if exc.name != "onnxruntime":
                raise
            return _fail(f"Brak onnxruntime i CUDAExecutionProvider.\n{CUDA_FIX}")
        if "CUDAExecutionProvider" not in ort.get_available_providers():
            return _fail(f"Brak CUDAExecutionProvider.\n{CUDA_FIX}")
        payload = run_checks()
    except RuntimeError as exc:
        return _fail(str(exc))
    except Exception as exc:  # noqa: BLE001
        return _fail(f"Preflight CUDA nie powiódł się ({type(exc).__name__}: {exc}).")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
