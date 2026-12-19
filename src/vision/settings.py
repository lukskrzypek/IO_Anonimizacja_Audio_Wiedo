"""Ustawienia detektorów z sekcji ``vision`` w ``config/profiles.yaml``."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from core.config import (
    DEFAULT_PROFILE,
    ENV_PROFILE,
    ConfigError,
    default_profiles_path,
    load_profile,
)

VALID_TILING = frozenset({"off", "auto", "on"})
VALID_MASK_MODES = frozenset({"pixelate", "blur"})


def repo_root() -> Path:
    return default_profiles_path().resolve().parents[1]


@dataclass(frozen=True)
class TilesConfig:
    """Kafelkowanie jednego detektora (``plate_tiles`` / ``face_tiles`` w profilu).

    ``enabled`` i ``min_width`` decydują, czy klatka idzie w kafelkach; ``size`` i ``overlap``
    opisują siatkę; ``global_pass`` dokłada przebieg na całej klatce; ``nms_iou`` i ``containment``
    sterują scalaniem; ``max_tiles_per_frame`` to limit (przekroczenie zmienia siatkę, nie pomija
    obszaru); ``full_every_n_frames`` to co ile klatek wideo robimy pełne kafelkowanie.
    """

    enabled: bool = False
    size: int = 640
    overlap: float = 0.25
    global_pass: bool = True
    nms_iou: float = 0.5
    max_tiles_per_frame: int = 48
    min_width: int = 0
    full_every_n_frames: int = 5
    containment: float = 0.9

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool) or not isinstance(self.global_pass, bool):
            raise ConfigError("tiles: enabled i global_pass muszą być true/false.")
        for name in ("size", "max_tiles_per_frame", "full_every_n_frames"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ConfigError(f"tiles.{name} musi być dodatnią liczbą całkowitą.")
        if isinstance(self.min_width, bool) or not isinstance(self.min_width, int):
            raise ConfigError("tiles.min_width musi być liczbą całkowitą >= 0.")
        if self.min_width < 0:
            raise ConfigError("tiles.min_width musi być liczbą całkowitą >= 0.")
        if not 0.0 <= self.overlap < 1.0:
            raise ConfigError("tiles.overlap musi być z zakresu [0, 1).")
        for name in ("nms_iou", "containment"):
            if not 0.0 < getattr(self, name) <= 1.0:
                raise ConfigError(f"tiles.{name} musi być z zakresu (0, 1].")


_TILES_FIELDS = frozenset(TilesConfig.__dataclass_fields__)


def _tiles_config(name: str, raw: Any) -> TilesConfig:
    if not isinstance(raw, dict):
        raise ConfigError(f"{name} musi być mapą.")
    unknown = set(raw) - _TILES_FIELDS
    if unknown:
        raise ConfigError(f"Nieznane pola {name}: {', '.join(sorted(unknown))}.")
    return TilesConfig(**raw)


@dataclass(frozen=True)
class VisionSettings:
    """Progi i ścieżki detektorów. Urządzenie i rozdzielczość biorą się z ``ProfileConfig``."""

    face_model_path: Path
    face_score_threshold: float
    face_nms_iou: float
    face_tiles: TilesConfig
    plate_model_path: Path
    plate_input_size: int
    plate_score_threshold: float
    plate_nms_iou: float
    plate_output_decoded: bool
    plate_tiles: TilesConfig
    text_model_path: Path
    text_det_side: int
    text_thresh: float
    text_box_thresh: float
    text_unclip_ratio: float
    text_min_box_px: int
    text_tiling: str
    text_tile_size: int
    text_tile_overlap: float
    text_tiling_min_side: int
    text_detect_every_n_frames: int
    scene_change_threshold: float
    scene_change_min_gap_ms: int
    mask_mode: str
    mask_pixel_blocks: int
    mask_blur_sigma_ratio: float
    mask_padding: float
    detect_every_n_frames: int
    hold_ms: int
    segment_iou: float
    video_encoder: str
    video_crf: int
    # wycinki oryginału do odzyskiwania (A3.3): kodek, jakość, długość kawałka, limit blobu
    restore_patch_codec: str = "h264"
    restore_patch_crf: int = 12
    restore_part_seconds: float = 10.0
    restore_max_blob_mb: int = 256

    def __post_init__(self) -> None:
        for name in ("face_score_threshold", "plate_score_threshold"):
            if not 0.0 < getattr(self, name) <= 1.0:
                raise ConfigError(f"{name} musi być z zakresu (0, 1].")
        for name in ("face_nms_iou", "plate_nms_iou"):
            if not 0.0 < getattr(self, name) <= 1.0:
                raise ConfigError(f"{name} musi być z zakresu (0, 1].")
        for name in ("plate_input_size",):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ConfigError(f"{name} musi być dodatnią liczbą całkowitą.")
        if self.plate_input_size % 32 != 0:
            raise ConfigError("plate_input_size musi być wielokrotnością 32.")
        if self.mask_mode not in VALID_MASK_MODES:
            raise ConfigError("mask_mode musi być pixelate albo blur.")
        for name in (
            "text_det_side",
            "text_min_box_px",
            "text_tile_size",
            "text_tiling_min_side",
            "text_detect_every_n_frames",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ConfigError(f"{name} musi być dodatnią liczbą całkowitą.")
        if self.text_det_side % 32 != 0:
            raise ConfigError("text_det_side musi być wielokrotnością 32.")
        for name in ("text_thresh", "text_box_thresh"):
            if not 0.0 < getattr(self, name) < 1.0:
                raise ConfigError(f"{name} musi być z zakresu (0, 1).")
        if self.text_unclip_ratio < 1.0:
            raise ConfigError("text_unclip_ratio musi być >= 1.")
        if not 0.0 <= self.text_tile_overlap < 1.0:
            raise ConfigError("text_tile_overlap musi być z zakresu [0, 1).")
        if self.text_tiling not in VALID_TILING:
            raise ConfigError("text_tiling musi być off, auto albo on.")
        if not 0.0 < self.scene_change_threshold <= 1.0:
            raise ConfigError("scene_change_threshold musi być z zakresu (0, 1].")
        gap = self.scene_change_min_gap_ms
        if isinstance(gap, bool) or not isinstance(gap, int) or gap < 0:
            raise ConfigError("scene_change_min_gap_ms musi być liczbą całkowitą >= 0.")
        for name in ("mask_pixel_blocks", "detect_every_n_frames"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ConfigError(f"{name} musi być dodatnią liczbą całkowitą.")
        if self.mask_pixel_blocks > 12:
            raise ConfigError(
                "mask_pixel_blocks nie może przekraczać 12 (maska musi być nieodwracalna)."
            )
        if self.mask_blur_sigma_ratio < 0.25 or not 0.0 <= self.mask_padding <= 1.0:
            raise ConfigError("mask_blur_sigma_ratio >= 0,25, a mask_padding z zakresu [0, 1].")
        if isinstance(self.hold_ms, bool) or not isinstance(self.hold_ms, int) or self.hold_ms < 0:
            raise ConfigError("hold_ms musi być liczbą całkowitą >= 0.")
        if not 0.0 < self.segment_iou <= 1.0:
            raise ConfigError("segment_iou musi być z zakresu (0, 1].")
        if not self.video_encoder.strip() or not 0 <= self.video_crf <= 51:
            raise ConfigError("video_encoder niepusty, video_crf z zakresu 0-51.")
        if self.restore_patch_codec not in {"h264", "ffv1"}:
            raise ConfigError("restore_patch_codec musi być h264 albo ffv1.")
        if not 0 <= self.restore_patch_crf <= 51 or self.restore_part_seconds <= 0:
            raise ConfigError("restore_patch_crf z zakresu 0-51, restore_part_seconds > 0.")
        if self.restore_max_blob_mb < 1:
            raise ConfigError("restore_max_blob_mb musi być >= 1.")


_DEFAULTS: dict[str, Any] = {
    "face_model_path": "models/face_detection_yunet_2023mar.onnx",
    "face_score_threshold": 0.6,
    "face_nms_iou": 0.3,
    "face_tiles": {},
    "plate_model_path": "models/yolo-v9-t-640-license-plates-end2end.onnx",
    "plate_input_size": 640,
    "plate_score_threshold": 0.15,
    "plate_nms_iou": 0.45,
    "plate_output_decoded": False,
    "plate_tiles": {},
    "text_model_path": "models/text_detection_en_ppocrv3_2023may.onnx",
    "text_det_side": 960,
    "text_thresh": 0.3,
    "text_box_thresh": 0.5,
    "text_unclip_ratio": 1.6,
    "text_min_box_px": 6,
    "text_tiling": "auto",
    "text_tile_size": 1280,
    "text_tile_overlap": 0.2,
    "text_tiling_min_side": 1920,
    "text_detect_every_n_frames": 10,
    "scene_change_threshold": 0.12,
    "scene_change_min_gap_ms": 200,
    "mask_mode": "pixelate",
    "mask_pixel_blocks": 6,
    "mask_blur_sigma_ratio": 0.5,
    "mask_padding": 0.15,
    "detect_every_n_frames": 1,
    "hold_ms": 300,
    "segment_iou": 0.3,
    "video_encoder": "libx264",
    "video_crf": 18,
    "restore_patch_codec": "h264",
    "restore_patch_crf": 12,
    "restore_part_seconds": 10.0,
    "restore_max_blob_mb": 256,
}


def load_vision_settings(name: str | None = None, path: Path | None = None) -> VisionSettings:
    """Wczytuje sekcję ``vision`` wybranego profilu. Brak sekcji oznacza wartości domyślne."""
    load_profile(name, path)  # sprawdza plik i nazwę profilu, rzuca ConfigError
    profile_name = name if name is not None else os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    profiles_path = default_profiles_path() if path is None else Path(path)
    raw = yaml.safe_load(profiles_path.read_text(encoding="utf-8"))
    section = raw[profile_name].get("vision")
    if section is None:
        section = {}
    if not isinstance(section, dict):
        raise ConfigError("Sekcja vision musi być mapą.")
    return settings_from_dict(section)


def settings_from_dict(section: dict[str, Any]) -> VisionSettings:
    unknown = set(section) - set(_DEFAULTS)
    if unknown:
        raise ConfigError(f"Nieznane pola vision: {', '.join(sorted(unknown))}.")
    merged = {**_DEFAULTS, **section}
    root = repo_root()
    face_path = Path(merged["face_model_path"])
    plate_path = Path(merged["plate_model_path"])
    text_path = Path(merged["text_model_path"])
    try:
        return VisionSettings(
            face_model_path=face_path if face_path.is_absolute() else root / face_path,
            face_score_threshold=float(merged["face_score_threshold"]),
            face_nms_iou=float(merged["face_nms_iou"]),
            face_tiles=_tiles_config("face_tiles", merged["face_tiles"]),
            plate_model_path=plate_path if plate_path.is_absolute() else root / plate_path,
            plate_input_size=merged["plate_input_size"],
            plate_score_threshold=float(merged["plate_score_threshold"]),
            plate_nms_iou=float(merged["plate_nms_iou"]),
            plate_output_decoded=bool(merged["plate_output_decoded"]),
            plate_tiles=_tiles_config("plate_tiles", merged["plate_tiles"]),
            text_model_path=text_path if text_path.is_absolute() else root / text_path,
            text_det_side=merged["text_det_side"],
            text_thresh=float(merged["text_thresh"]),
            text_box_thresh=float(merged["text_box_thresh"]),
            text_unclip_ratio=float(merged["text_unclip_ratio"]),
            text_min_box_px=merged["text_min_box_px"],
            text_tiling=_tiling_mode(merged["text_tiling"]),
            text_tile_size=merged["text_tile_size"],
            text_tile_overlap=float(merged["text_tile_overlap"]),
            text_tiling_min_side=merged["text_tiling_min_side"],
            text_detect_every_n_frames=merged["text_detect_every_n_frames"],
            scene_change_threshold=float(merged["scene_change_threshold"]),
            scene_change_min_gap_ms=merged["scene_change_min_gap_ms"],
            mask_mode=str(merged["mask_mode"]),
            mask_pixel_blocks=merged["mask_pixel_blocks"],
            mask_blur_sigma_ratio=float(merged["mask_blur_sigma_ratio"]),
            mask_padding=float(merged["mask_padding"]),
            detect_every_n_frames=merged["detect_every_n_frames"],
            hold_ms=merged["hold_ms"],
            segment_iou=float(merged["segment_iou"]),
            video_encoder=str(merged["video_encoder"]),
            video_crf=int(merged["video_crf"]),
            restore_patch_codec=str(merged["restore_patch_codec"]),
            restore_patch_crf=int(merged["restore_patch_crf"]),
            restore_part_seconds=float(merged["restore_part_seconds"]),
            restore_max_blob_mb=int(merged["restore_max_blob_mb"]),
        )
    except (TypeError, ValueError) as exc:
        raise ConfigError("Sekcja vision ma niepoprawne pola.") from exc


def _tiling_mode(value: Any) -> str:
    # YAML czyta goły off/on jako False/True
    if value is False:
        return "off"
    if value is True:
        return "on"
    return str(value)
