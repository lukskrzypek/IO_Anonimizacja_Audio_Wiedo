"""Ustawienia modułu audio (profil dev/gpu, model, urządzenie, margines, fade).

Źródła, od najwyższego priorytetu: argumenty `AudioSettings(...)`, zmienne środowiskowe
`ANON_AUDIO_*`, wartości domyślne profilu. Urządzenie CUDA zawsze ma fallback na CPU.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, TypedDict


class _ProfileDefaults(TypedDict):
    model: str
    device: str
    compute_type: str
    beam_size: int


PROFILE_DEFAULTS: dict[str, _ProfileDefaults] = {
    "dev": {"model": "base", "device": "cpu", "compute_type": "int8", "beam_size": 1},
    "gpu": {"model": "small", "device": "cuda", "compute_type": "float16", "beam_size": 5},
}
# Modele mieszczące się w ~3 GB VRAM (fp16). Inna nazwa tylko przy jawnym model_dir.
ALLOWED_MODELS = {
    "tiny", "tiny.en", "base", "base.en", "small", "small.en", "medium", "medium.en",
}  # fmt: skip


REPO_ROOT = Path(__file__).resolve().parents[2]


def default_model_dir() -> str | None:
    """`<korzeń repo>/models`, jeśli istnieje (gdy ANON_AUDIO_MODEL_DIR nie jest ustawiona)."""
    candidate = REPO_ROOT / "models"
    return str(candidate) if candidate.is_dir() else None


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
    def from_env(cls, **overrides: Any) -> AudioSettings:
        env = os.environ
        base = cls(
            profile=env.get("ANON_AUDIO_PROFILE") or env.get("APP_PROFILE") or "dev",
            model=env.get("ANON_AUDIO_MODEL") or None,
            device=env.get("ANON_AUDIO_DEVICE") or None,
            compute_type=env.get("ANON_AUDIO_COMPUTE_TYPE") or None,
            model_dir=env.get("ANON_AUDIO_MODEL_DIR") or default_model_dir(),
            margin_ms=_env_int("ANON_AUDIO_MARGIN_MS", 150),
            fade_ms=_env_int("ANON_AUDIO_FADE_MS", 20),
        )
        return replace(base, **overrides)

    def resolved(self) -> AudioSettings:
        """Uzupełnia domyślne wartości profilu i waliduje."""
        if self.profile not in PROFILE_DEFAULTS:
            raise AudioConfigError(f"Nieznany profil '{self.profile}' (dev | gpu).")
        defaults = PROFILE_DEFAULTS[self.profile]
        model = _resolve_model(self.model or defaults["model"], self.model_dir)
        if self.margin_ms < 0 or self.fade_ms < 0:
            raise AudioConfigError("margin_ms i fade_ms muszą być >= 0.")
        return replace(
            self,
            model=model,
            device=self.device or defaults["device"],
            compute_type=self.compute_type or defaults["compute_type"],
            beam_size=self.beam_size or defaults["beam_size"],
        )


def cuda_available() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:  # noqa: BLE001 - brak/uszkodzone CUDA to po prostu CPU
        return False


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise AudioConfigError(f"Zmienna {name} musi być liczbą całkowitą.") from exc
    if value < 0:
        raise AudioConfigError(f"Zmienna {name} musi być >= 0.")
    return value


def _resolve_model(model: str, model_dir: str | None) -> str:
    """Nazwa z ``ALLOWED_MODELS`` albo ścieżka przy jawnym ``model_dir``.

    Istniejący katalog na dysku nie jest modelem, dopóki nie podano ``model_dir``.
    """
    if model in ALLOWED_MODELS:
        return model
    if model_dir:
        candidate = Path(model)
        if not candidate.is_absolute():
            candidate = Path(model_dir) / model
        return str(candidate)
    allowed = ", ".join(sorted(ALLOWED_MODELS))
    raise AudioConfigError(
        f"Model '{model}' niedozwolony (limit ~3 GB VRAM). "
        f"Dozwolone: {allowed} albo nazwa przy jawnym model_dir."
    )


def effective_device(settings: AudioSettings) -> tuple[str, str]:
    """(device, compute_type) po uwzględnieniu fallbacku na CPU."""
    resolved = settings.resolved()
    compute = resolved.compute_type or "int8"
    if resolved.device in ("cuda", "auto") and cuda_available():
        return "cuda", "float16" if compute == "int8" else compute
    if compute in ("float16", "int8_float16"):
        return "cpu", "int8"
    return "cpu", compute
