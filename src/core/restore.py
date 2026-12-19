"""Zapis oryginalnych fragmentów (pseudonimizacja odwracalna) i ``restore_original`` (A3.3).

Zapisywane są wyłącznie fragmenty pod maskami i wyciszeniami, nie cały plik. Każdy blob trafia do
``security.save_mapping`` (AES-256-GCM, AAD = job_id + det_id, klucz z hasła głównego); ``core`` nie
widzi kluczy. Wpis ``_manifest`` (też zaszyfrowany) opisuje zadanie: plik wynikowy, kontener,
klucze kawałków obrazu, zakresy audio i parametry dźwięku. Manifest zapisuje się na końcu, więc
przerwany zapis nie zostawia zadania, które da się „odzyskać” w połowie.

``restore_original`` najpierw woła ``security.authorize_restore`` (rola, ponowne 2FA, audyt).
Dopiero potem odszyfrowuje, nakłada obraz (``registry.get_video_originals``) i podmienia próbki
audio, a wynik zapisuje obok pliku zanonimizowanego jako ``<nazwa>_restored.<ext>``. Zmanipulowany
blob albo brak mapowania daje wyjątek i żadnego pliku wynikowego. Do logów audytowych trafiają
tylko liczby i kody, nigdy zawartość ani klucze.
"""

from __future__ import annotations

import io
import json
import logging
import re
import tempfile
import time
import wave
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

import security
from core.config import ProfileConfig, load_profile
from core.errors import MediaError, ValidationError
from core.media import AudioParams, Container, mux, split_streams
from core.registry import get_audio_originals, get_video_originals
from core.types import Detection
from core.validation import validate_media

logger = logging.getLogger(__name__)
perf_logger = logging.getLogger("perf")

MANIFEST_ID = "_manifest"
MANIFEST_VERSION = 1
_JOB_ID = re.compile(r"^job_[0-9a-f]{12}$")
_AUDIO_TYPES = frozenset({"speech_pii", "voice"})
_VIDEO_TYPES = frozenset({"face", "plate", "text"})
_CONTAINERS = ("mp4", "mov", "mp3")

_BAD_JOB = "Identyfikator zadania musi mieć postać job_ i 12 znaków szesnastkowych."
_BAD_OUTPUT = "Plik wynikowy musi mieć rozszerzenie .mp4, .mov albo .mp3."
_SAVE_FAILED = "Nie udało się zapisać oryginalnych fragmentów. Zadanie przerwano."
_NO_MAPPING = "Brak zapisanych oryginałów dla tego zadania. Nie ma czego odzyskać."
_CORRUPT = "Zapisane oryginały są uszkodzone albo zmienione. Odzyskiwanie przerwano."
_NO_OUTPUT = "Brak pliku zanonimizowanego tego zadania. Odzyskiwanie przerwano."
_NO_VIDEO_MODULE = "Moduł wideo nie jest dostępny, więc nie da się odtworzyć obrazu."
_RESTORE_FAILED = "Nie udało się odzyskać oryginału. Plik wynikowy nie powstał."
_AUDIO_MISMATCH = "Parametry dźwięku nie zgadzają się z zapisanym oryginałem."


@dataclass(frozen=True)
class OriginalsSummary:
    """Ile kawałków obrazu i segmentów audio zapisano (bez zawartości)."""

    video_parts: int
    audio_segments: int


def check_job_id(job_id: str) -> None:
    if not isinstance(job_id, str) or not _JOB_ID.match(job_id):
        raise ValidationError("job_id_invalid", _BAD_JOB)


def _container_of(path: Path) -> Container:
    suffix = path.suffix.lower().lstrip(".")
    if suffix not in _CONTAINERS:
        raise ValidationError("output_format_invalid", _BAD_OUTPUT)
    return suffix  # type: ignore[return-value]


def _write_detection_blobs(
    job_id: str,
    input_path: Path,
    detections: Sequence[Detection],
    *,
    audio_originals: dict[str, bytes] | None,
    container: Container | None,
) -> tuple[list[str], dict[str, dict[str, int]]]:
    """Zapisuje wycinki wideo i segmenty audio. Zwraca klucze i zakresy (bez manifestu)."""
    kept = [d for d in detections if d.status != "rejected"]
    video_keys: list[str] = []
    audio_ranges: dict[str, dict[str, int]] = {}
    registered = get_video_originals()
    video_dets = [d for d in kept if d.type in _VIDEO_TYPES and d.bbox is not None]
    if registered is not None and video_dets and container != "mp3":
        extractor, _ = registered
        for key, blob in extractor(str(input_path), video_dets, None):
            security.save_mapping(job_id, key, blob)
            video_keys.append(key)
    for det in kept:
        segment = (audio_originals or {}).get(det.id)
        if det.type in _AUDIO_TYPES and segment is not None:
            security.save_mapping(job_id, det.id, segment)
            audio_ranges[det.id] = {"start_ms": det.start_ms, "end_ms": det.end_ms}
    return video_keys, audio_ranges


def save_detection_mappings(
    job_id: str,
    input_path: str | Path,
    detections: Sequence[Detection],
) -> OriginalsSummary:
    """Zapisuje mapowania podanych detekcji bez zmiany ``_manifest`` (maska ręczna, v0.6).

    Wideo: wycinki z ``input_path`` przez zarejestrowany ekstraktor. Audio: segmenty z
    ``extract_original_segments``, gdy materiał ma dźwięk. Brak zarejestrowanego modułu
    pomija ten rodzaj (jak przy atrapie). Render i tak przebuduje manifest.
    """
    check_job_id(job_id)
    source = Path(input_path)
    started = time.perf_counter()
    audio_originals: dict[str, bytes] = {}
    container: Container | None
    try:
        container = _container_of(source) if source.suffix else None
    except ValidationError:
        container = None
    try:
        extractor = get_audio_originals()
        audio_dets = [d for d in detections if d.type in _AUDIO_TYPES and d.status != "rejected"]
        if extractor is not None and audio_dets and source.is_file():
            audio_originals = extractor(str(source), audio_dets)
        video_keys, audio_ranges = _write_detection_blobs(
            job_id,
            source,
            detections,
            audio_originals=audio_originals,
            container=container,
        )
    except (ValidationError, MediaError):
        raise
    except Exception as exc:
        logger.error("save detection mappings failed: %s", type(exc).__name__)
        raise MediaError("originals_save_failed", _SAVE_FAILED) from exc
    summary = OriginalsSummary(len(video_keys), len(audio_ranges))
    perf_logger.info(
        "perf stage=save_detection_mappings seconds=%.6f video_parts=%d audio_segments=%d",
        time.perf_counter() - started,
        summary.video_parts,
        summary.audio_segments,
    )
    return summary


def save_originals(
    job_id: str,
    input_path: str | Path,
    detections: Sequence[Detection],
    output_path: str | Path,
    *,
    audio_originals: dict[str, bytes] | None = None,
    audio_params: AudioParams | None = None,
) -> OriginalsSummary:
    """Zapisuje zaszyfrowane oryginalne fragmenty detekcji (poza ``rejected``) i manifest.

    ``audio_originals`` to ``PipelineResult.original_audio``. Obraz jest wycinany z
    ``input_path`` kolejnymi kawałkami (w pamięci jest jeden blob naraz).
    """
    check_job_id(job_id)
    destination = Path(output_path)
    container = _container_of(destination)
    started = time.perf_counter()
    try:
        video_keys, audio_ranges = _write_detection_blobs(
            job_id,
            Path(input_path),
            detections,
            audio_originals=audio_originals,
            container=container,
        )
        manifest = {
            "v": MANIFEST_VERSION,
            "output": str(destination),
            "container": container,
            "video_keys": video_keys,
            "audio": audio_ranges,
            "audio_params": _params_to_dict(audio_params),
        }
        security.save_mapping(job_id, MANIFEST_ID, json.dumps(manifest).encode("utf-8"))
    except (ValidationError, MediaError):
        raise
    except Exception as exc:
        logger.error("save originals failed: %s", type(exc).__name__)
        raise MediaError("originals_save_failed", _SAVE_FAILED) from exc
    summary = OriginalsSummary(len(video_keys), len(audio_ranges))
    perf_logger.info(
        "perf stage=save_originals seconds=%.6f video_parts=%d audio_segments=%d",
        time.perf_counter() - started,
        summary.video_parts,
        summary.audio_segments,
    )
    security.audit(
        "originals_saved",
        "system",
        job_id,
        {"video_parts": summary.video_parts, "audio_segments": summary.audio_segments},
    )
    return summary


def _params_to_dict(params: AudioParams | None) -> dict[str, Any] | None:
    if params is None:
        return None
    return {
        "codec": params.codec,
        "sample_rate": params.sample_rate,
        "channels": params.channels,
        "bit_rate": params.bit_rate,
    }


def _params_from_dict(raw: Any) -> AudioParams | None:
    if not isinstance(raw, dict):
        return None
    return AudioParams(
        codec=str(raw["codec"]),
        sample_rate=raw.get("sample_rate"),
        channels=raw.get("channels"),
        bit_rate=raw.get("bit_rate"),
    )


def restore_original(
    session: security.Session,
    job_id: str,
    totp_code: str,
    profile: ProfileConfig | None = None,
) -> Path:
    """Odzyskuje oryginał zadania. Zwraca ścieżkę ``<nazwa>_restored.<ext>``.

    Kolejność jest stała: ``authorize_restore`` (wyjątki ``security`` przechodzą bez zmian),
    potem odszyfrowanie. Brak mapowania to ``ValidationError`` (``restore_no_mapping``),
    zmanipulowany blob to ``MediaError`` (``restore_corrupted``); w obu przypadkach nie powstaje
    żaden plik wynikowy. Każdy wynik trafia do logu audytowego (``restore_completed`` albo
    ``restore_failed`` z kodem).
    """
    check_job_id(job_id)
    security.authorize_restore(session, job_id, totp_code)
    active = profile if profile is not None else load_profile()
    started = time.perf_counter()
    try:
        result, video_parts, audio_segments = _restore(job_id, active)
    except BaseException as exc:
        error = _translate(exc)
        security.audit("restore_failed", session.login, job_id, {"reason": _code_of(error)})
        if error is exc:
            raise
        raise error from exc
    perf_logger.info("perf stage=restore seconds=%.6f", time.perf_counter() - started)
    security.audit(
        "restore_completed",
        session.login,
        job_id,
        {"video_parts": video_parts, "audio_segments": audio_segments},
    )
    return result


def _code_of(error: BaseException) -> str:
    code = getattr(error, "code", None)
    return code if isinstance(code, str) else type(error).__name__


def _translate(exc: BaseException) -> BaseException:
    if isinstance(exc, security.NotFoundError):
        return ValidationError("restore_no_mapping", _NO_MAPPING)
    if isinstance(exc, security.DecryptionError):
        return MediaError("restore_corrupted", _CORRUPT)
    if isinstance(exc, ValidationError | MediaError | KeyboardInterrupt | SystemExit):
        return exc
    logger.error("restore failed: %s", type(exc).__name__)
    return MediaError("restore_failed", _RESTORE_FAILED)


def _restore(job_id: str, profile: ProfileConfig) -> tuple[Path, int, int]:
    manifest = json.loads(security.load_mapping(job_id, MANIFEST_ID))
    if not isinstance(manifest, dict) or manifest.get("v") != MANIFEST_VERSION:
        raise MediaError("restore_corrupted", _CORRUPT)
    anonymized = Path(str(manifest["output"]))
    if not anonymized.is_file():
        raise MediaError("restore_output_missing", _NO_OUTPUT)
    container = _container_of(anonymized)
    video_keys: list[str] = list(manifest["video_keys"])
    audio_ranges: dict[str, dict[str, int]] = dict(manifest["audio"])
    params = _params_from_dict(manifest.get("audio_params"))
    destination = anonymized.with_name(f"{anonymized.stem}_restored{anonymized.suffix}")
    partial = destination.with_name(f".{destination.stem}.partial{destination.suffix}")

    profile.data_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(prefix="restore-", dir=profile.data_dir) as raw:
            workdir = Path(raw)
            video_path, audio_path = split_streams(validate_media(anonymized), workdir)
            if video_keys:
                video_path = _restore_video(job_id, video_keys, video_path, workdir)
            if audio_ranges and audio_path is not None:
                audio_path = _restore_audio(job_id, audio_ranges, audio_path, workdir)
            mux(video_path, audio_path, partial, container=container, audio_params=params)
            partial.replace(destination)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    return destination, len(video_keys), len(audio_ranges)


def _restore_video(job_id: str, keys: list[str], video_path: Path | None, workdir: Path) -> Path:
    registered = get_video_originals()
    if registered is None or video_path is None:
        raise MediaError("restore_video_unavailable", _NO_VIDEO_MODULE)
    patch_dir = workdir / "patches"
    patch_dir.mkdir()
    for key in keys:  # najpierw wszystko odszyfrować: zmanipulowany blob przerywa przed obrazem
        (patch_dir / f"{key}.anp").write_bytes(security.load_mapping(job_id, key))
    restored = workdir / f"video_restored{video_path.suffix}"
    registered[1](str(video_path), str(restored), str(patch_dir))
    return restored


def _restore_audio(
    job_id: str, ranges: dict[str, dict[str, int]], audio_path: Path, workdir: Path
) -> Path:
    with wave.open(str(audio_path), "rb") as reader:
        channels, rate, width = reader.getnchannels(), reader.getframerate(), reader.getsampwidth()
        frames = reader.readframes(reader.getnframes())
    if width != 2:
        raise MediaError("restore_failed", _AUDIO_MISMATCH)
    samples = np.frombuffer(frames, dtype="<i2").reshape(-1, channels).copy()
    for det_id, span in ranges.items():
        blob = security.load_mapping(job_id, det_id)
        with wave.open(io.BytesIO(blob), "rb") as segment:
            if segment.getframerate() != rate or segment.getnchannels() != channels:
                raise MediaError("restore_failed", _AUDIO_MISMATCH)
            raw_piece = np.frombuffer(segment.readframes(segment.getnframes()), dtype="<i2")
        piece = raw_piece.reshape(-1, channels)
        start = max(0, int(round(span["start_ms"] * rate / 1000.0)))
        end = min(len(samples), start + len(piece))
        samples[start:end] = piece[: end - start]
    restored = workdir / "audio_restored.wav"
    with wave.open(str(restored), "wb") as writer:
        writer.setnchannels(channels)
        writer.setsampwidth(2)
        writer.setframerate(rate)
        writer.writeframes(samples.astype("<i2").tobytes())
    return restored
