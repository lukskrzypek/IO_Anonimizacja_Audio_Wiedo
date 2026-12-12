"""Profile środowiska i konfiguracja zadania (CONTRACTS.md sekcja 1)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from core.errors import ValidationError

VALID_DEVICES = frozenset({"cpu", "cuda"})
VALID_SCOPE = frozenset({"face", "txt", "audio"})
VALID_VOICE_MODES = frozenset({"mute", "modify"})
VALID_LANGUAGES = frozenset({"pl", "en"})

DEFAULT_PROFILE = "dev"
ENV_PROFILE = "APP_PROFILE"
DEFAULT_MAX_UPLOAD_BYTES = 2 * 1024 * 1024 * 1024  # CONTRACTS v0.3 pkt e

_PROFILE_FIELDS = (
    "device",
    "face_model",
    "text_model",
    "asr_model",
    "max_detection_resolution",
    "data_dir",
    "samples_dir",
    "output_dir",
    "mappings_dir",
)
_PATH_FIELDS = ("data_dir", "samples_dir", "output_dir", "mappings_dir")
_MODEL_FIELDS = ("face_model", "text_model", "asr_model")


class ConfigError(Exception):
    """Nie da się wczytać profilu: zły plik, nieznana nazwa albo niepoprawne pole."""


def default_profiles_path() -> Path:
    return Path(__file__).resolve().parents[2] / "config" / "profiles.yaml"


@dataclass(frozen=True)
class ProfileConfig:
    device: str
    face_model: str
    text_model: str
    asr_model: str
    max_detection_resolution: int
    data_dir: Path
    samples_dir: Path
    output_dir: Path
    mappings_dir: Path
    max_upload_bytes: int = DEFAULT_MAX_UPLOAD_BYTES
    reporter_photos_dir: Path | None = None

    @property
    def photos_dir(self) -> Path:
        """Katalog zdjęć reportera (domyślnie ``data_dir/reporter_photos``)."""
        if self.reporter_photos_dir is not None:
            return self.reporter_photos_dir
        return self.data_dir / "reporter_photos"

    def __post_init__(self) -> None:
        limit = self.max_upload_bytes
        if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
            raise ConfigError("max_upload_bytes musi być dodatnią liczbą całkowitą.")
        if self.reporter_photos_dir is not None and not isinstance(self.reporter_photos_dir, Path):
            raise ConfigError("reporter_photos_dir musi być ścieżką.")
        if self.device not in VALID_DEVICES:
            raise ConfigError("device musi być cpu albo cuda.")
        for name in _MODEL_FIELDS:
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ConfigError(f"{name} musi być niepustą nazwą modelu.")
        height = self.max_detection_resolution
        if isinstance(height, bool) or not isinstance(height, int) or height <= 0:
            raise ConfigError("max_detection_resolution musi być dodatnią liczbą całkowitą.")
        for name in _PATH_FIELDS:
            if not isinstance(getattr(self, name), Path):
                raise ConfigError(f"{name} musi być ścieżką.")


def load_profile(name: str | None = None, path: Path | None = None) -> ProfileConfig:
    """Wczytuje profil. Nazwa z argumentu, inaczej ze zmiennej APP_PROFILE, inaczej dev."""
    if name is None:
        profile_name = os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    else:
        profile_name = name
    profiles_path = default_profiles_path() if path is None else Path(path)
    if not profiles_path.is_file():
        raise ConfigError(f"Brak pliku profili: {profiles_path}")
    try:
        raw = yaml.safe_load(profiles_path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise ConfigError(f"Niepoprawny YAML w {profiles_path}.") from exc
    if not isinstance(raw, dict):
        raise ConfigError("Plik profili musi być mapą nazw profili.")
    data = raw.get(profile_name)
    if not isinstance(data, dict):
        raise ConfigError(f"Nieznany profil: {profile_name}.")
    missing = [field for field in _PROFILE_FIELDS if field not in data]
    if missing:
        raise ConfigError(f"Profil {profile_name} nie ma pól: {', '.join(missing)}.")
    photos = data.get("reporter_photos_dir")
    try:
        return ProfileConfig(
            max_upload_bytes=data.get("max_upload_bytes", DEFAULT_MAX_UPLOAD_BYTES),
            reporter_photos_dir=None if photos is None else Path(photos),
            device=data["device"],
            face_model=data["face_model"],
            text_model=data["text_model"],
            asr_model=data["asr_model"],
            max_detection_resolution=data["max_detection_resolution"],
            data_dir=Path(data["data_dir"]),
            samples_dir=Path(data["samples_dir"]),
            output_dir=Path(data["output_dir"]),
            mappings_dir=Path(data["mappings_dir"]),
        )
    except ConfigError:
        raise
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Profil {profile_name} ma niepoprawne pola.") from exc


def _as_tuple(value: Any, field_name: str) -> tuple[str, ...]:
    if isinstance(value, str) or not isinstance(value, (list, tuple)):
        raise ValidationError(
            f"{field_name}_invalid",
            f"Pole {field_name} musi być listą.",
        )
    return tuple(value)


@dataclass(frozen=True)
class JobConfig:
    """Konfiguracja jednego zadania anonimizacji (CONTRACTS.md sekcja 1).

    ``scope``: ``face`` to twarze i tablice (CONTRACTS v0.3 pkt g), ``txt`` to tekst
    w kadrze, ``audio`` to mowa i głos.
    """

    scope: tuple[str, ...]
    voice_mode: str = "mute"
    reporter_photos: tuple[str, ...] = ()
    retention_days: int = 14
    language: str = "pl"

    def __post_init__(self) -> None:
        scope = _as_tuple(self.scope, "scope")
        object.__setattr__(self, "scope", scope)
        if len(scope) == 0:
            raise ValidationError("scope_empty", "Zakres anonimizacji nie może być pusty.")
        if len(scope) != len(set(scope)) or any(item not in VALID_SCOPE for item in scope):
            raise ValidationError(
                "scope_invalid",
                "Zakres musi być niepustą kombinacją face, txt i audio, bez powtórzeń.",
            )

        photos = _as_tuple(self.reporter_photos, "reporter_photos")
        object.__setattr__(self, "reporter_photos", photos)
        if any(not isinstance(photo, str) or not photo.strip() for photo in photos):
            raise ValidationError(
                "reporter_photos_invalid",
                "Zdjęcia reportera muszą być niepustymi ścieżkami.",
            )

        days = self.retention_days
        if isinstance(days, bool) or not isinstance(days, int) or not 5 <= days <= 30:
            raise ValidationError(
                "retention_out_of_range",
                "Retencja musi wynosić od 5 do 30 dni.",
            )
        if self.voice_mode not in VALID_VOICE_MODES:
            raise ValidationError("voice_mode_invalid", "Tryb głosu musi być mute albo modify.")
        if self.language not in VALID_LANGUAGES:
            raise ValidationError("language_invalid", "Język musi być pl albo en.")

    def to_dict(self) -> dict[str, Any]:
        return {
            "scope": list(self.scope),
            "voice_mode": self.voice_mode,
            "reporter_photos": list(self.reporter_photos),
            "retention_days": self.retention_days,
            "language": self.language,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> JobConfig:
        if not isinstance(data, dict):
            raise ValidationError("config_invalid", "Konfiguracja zadania musi być obiektem.")
        if "scope" not in data:
            raise ValidationError("scope_empty", "Zakres anonimizacji jest wymagany.")
        return cls(
            scope=data["scope"],
            voice_mode=data.get("voice_mode", "mute"),
            reporter_photos=data.get("reporter_photos", ()),
            retention_days=data.get("retention_days", 14),
            language=data.get("language", "pl"),
        )
