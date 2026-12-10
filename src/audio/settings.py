"""Ustawienia modułu audio (profil dev/gpu, model, urządzenie, margines, fade).

Źródła, od najwyższego priorytetu: argumenty `AudioSettings(...)`, zmienne środowiskowe
`ANON_AUDIO_*`, wartości domyślne profilu. Urządzenie CUDA zawsze ma fallback na CPU.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

PROFILE_DEFAULTS = {
    "dev": {"model": "base", "device": "cpu", "compute_type": "int8", "beam_size": 1},
    "gpu": {"model": "small", "device": "cuda", "compute_type": "float16", "beam_size": 5},
}
# Modele mieszczące się w ~3 GB VRAM (fp16). Większe tylko przez jawną ścieżkę lokalną.
ALLOWED_MODELS = {
    "tiny", "tiny.en", "base", "base.en", "small", "small.en", "medium", "medium.en",
}  # fmt: skip


class AudioConfigError(Exception):
    """Błędna konfiguracja modułu audio (np. model spoza listy dopuszczonych)."""


class AudioModelError(Exception):
    """Brak modelu ASR na dysku (moduł nie pobiera niczego z sieci)."""


@dataclass(frozen=True)
class AudioSettings:
    profile: str = "dev"
    model: str | None = None  # None -> domyślny dla profilu
    device: str | None = None  # "cpu" | "cuda" | "auto"
    compute_type: str | None = None
    model_dir: str | None = None  # katalog z pobranymi modelami (download_root)
    margin_ms: int = 150
    fade_ms: int = 20
    beam_size: int | None = None
    vad_filter: bool = True

    @classmethod
    def from_env(cls, **overrides) -> AudioSettings:
        env = os.environ
        base = cls(
            profile=env.get("ANON_AUDIO_PROFILE", "dev"),
            model=env.get("ANON_AUDIO_MODEL"),
            device=env.get("ANON_AUDIO_DEVICE"),
            compute_type=env.get("ANON_AUDIO_COMPUTE_TYPE"),
            model_dir=env.get("ANON_AUDIO_MODEL_DIR"),
            margin_ms=int(env.get("ANON_AUDIO_MARGIN_MS", 150)),
            fade_ms=int(env.get("ANON_AUDIO_FADE_MS", 20)),
        )
        return replace(base, **overrides)

    def resolved(self) -> AudioSettings:
        """Uzupełnia domyślne wartości profilu i waliduje."""
        if self.profile not in PROFILE_DEFAULTS:
            raise AudioConfigError(f"Nieznany profil '{self.profile}' (dev | gpu).")
        d = PROFILE_DEFAULTS[self.profile]
        model = self.model or d["model"]
        if model not in ALLOWED_MODELS and not Path(model).exists():
            raise AudioConfigError(
                f"Model '{model}' niedozwolony (limit ~3 GB VRAM). "
                f"Dozwolone: {sorted(ALLOWED_MODELS)} lub lokalna ścieżka."
            )
        if self.margin_ms < 0 or self.fade_ms < 0:
            raise AudioConfigError("margin_ms i fade_ms muszą być >= 0.")
        return replace(
            self,
            model=model,
            device=self.device or d["device"],
            compute_type=self.compute_type or d["compute_type"],
            beam_size=self.beam_size or d["beam_size"],
        )


def cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:  # noqa: BLE001 - brak/uszkodzone CUDA to po prostu CPU
        return False


def effective_device(settings: AudioSettings) -> tuple[str, str]:
    """(device, compute_type) po uwzględnieniu fallbacku na CPU."""
    s = settings.resolved()
    if s.device in ("cuda", "auto") and cuda_available():
        return "cuda", s.compute_type if s.compute_type != "int8" else "float16"
    return "cpu", "int8" if s.compute_type in ("float16", "int8_float16") else s.compute_type
