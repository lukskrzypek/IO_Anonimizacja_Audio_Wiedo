"""Ponowne nałożenie masek na ORYGINAŁ wg aktualnych detekcji (CONTRACTS v0.4 pkt c, v0.6).

Worker woła ``render_job`` w trybie ``--render``. Detekcje ``rejected`` nie są maskowane.
Po złożeniu wyniku ``save_originals`` przebudowuje manifest, żeby ``restore_original``
zgadzał się z aktualną listą. API i worker nie importują wnętrzności ``vision``/``audio``.
"""

from __future__ import annotations

import logging
import os
import shutil
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

from core.config import DEFAULT_PROFILE, ENV_PROFILE, JobConfig, ProfileConfig, load_profile
from core.errors import MediaError, ValidationError
from core.media import mux, probe_audio, split_streams
from core.pipeline import PipelineResult, pipeline_warnings, timed
from core.registry import get_audio_masker, get_audio_originals, get_video_masker
from core.restore import check_job_id, save_originals
from core.types import Detection
from core.validation import validate_media

logger = logging.getLogger(__name__)

_VIDEO_TYPES = frozenset({"face", "plate", "text"})
_AUDIO_TYPES = frozenset({"speech_pii", "voice"})
_VIDEO_FAILED = "Nie udało się ponownie nałożyć masek na obraz. Poprzedni wynik zostaje."
_AUDIO_FAILED = "Nie udało się ponownie wyciszyć dźwięku. Poprzedni wynik zostaje."
_SAME_PATH = "Plik wynikowy nie może być tym samym plikiem co plik wejściowy."


def render_job(
    job_id: str,
    input_path: str | Path,
    output_path: str | Path,
    detections: Sequence[Detection],
    config: JobConfig,
    profile: ProfileConfig | None = None,
    on_stage: Callable[[str], None] | None = None,
) -> PipelineResult:
    """Maskuje oryginał wg ``detections`` (poza ``rejected``) i zapisuje nowy wynik.

    Zapis jest atomowy (``.partial`` → ``replace``). Przy błędzie poprzedni plik wynikowy
    zostaje nietknięty.
    """
    check_job_id(job_id)
    active = profile if profile is not None else load_profile()
    profile_name = os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    source = Path(input_path)
    destination = Path(output_path)
    if _same_file(source, destination):
        raise ValidationError("output_same_as_input", _SAME_PATH)
    timings: dict[str, float] = {}
    original_audio: dict[str, bytes] = {}
    audio_path: Path | None = None

    def notify(stage: str) -> None:
        if on_stage is not None:
            on_stage(stage)

    active.data_dir.mkdir(parents=True, exist_ok=True)
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(f".{destination.stem}.partial{destination.suffix}")
    kept = [d for d in detections if d.status != "rejected"]

    try:
        with tempfile.TemporaryDirectory(prefix="render-", dir=active.data_dir) as raw_workdir:
            workdir = Path(raw_workdir)
            notify("validate")
            with timed("validate", timings, profile_name):
                info = validate_media(source)
            notify("split")
            with timed("split", timings, profile_name):
                video_path, audio_path = split_streams(info, workdir)
            audio_params = probe_audio(source) if audio_path is not None else None

            video_out = video_path
            audio_out = audio_path
            if video_path is not None:
                video_out = workdir / f"video_rendered{video_path.suffix}"
                notify("video")
                with timed("video", timings, profile_name):
                    _mask_video(video_path, video_out, list(kept))
            if audio_path is not None:
                audio_out = workdir / "audio_rendered.wav"
                notify("audio")
                with timed("audio", timings, profile_name):
                    _mask_audio(audio_path, audio_out, list(kept))
                original_audio = _audio_originals(audio_path, list(kept))

            notify("mux")
            with timed("mux", timings, profile_name):
                mux(
                    video_out,
                    audio_out,
                    partial,
                    container=info.container,
                    audio_params=audio_params,
                )
            notify("save_originals")
            with timed("save_originals", timings, profile_name):
                save_originals(
                    job_id,
                    source,
                    list(detections),
                    destination,
                    audio_originals=original_audio,
                    audio_params=audio_params,
                )
            partial.replace(destination)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    ordered = tuple(sorted(detections, key=lambda item: (item.start_ms, item.id)))
    return PipelineResult(
        output_path=destination,
        detections=ordered,
        timings=dict(timings),
        warnings=pipeline_warnings(config.scope),
        original_audio=original_audio if audio_path is not None else {},
    )


def _mask_video(source: Path, destination: Path, detections: list[Detection]) -> None:
    masker = get_video_masker()
    video_dets = [d for d in detections if d.type in _VIDEO_TYPES and d.bbox is not None]
    if masker is None:
        shutil.copyfile(source, destination)
        return
    try:
        masker(str(source), str(destination), video_dets)
    except (ValidationError, MediaError):
        raise
    except Exception as exc:
        logger.error("render video failed: %s", type(exc).__name__)
        raise MediaError("video_failed", _VIDEO_FAILED) from exc


def _mask_audio(source: Path, destination: Path, detections: list[Detection]) -> None:
    masker = get_audio_masker()
    audio_dets = [d for d in detections if d.type in _AUDIO_TYPES]
    if masker is None:
        shutil.copyfile(source, destination)
        return
    try:
        masker(str(source), str(destination), audio_dets)
    except (ValidationError, MediaError):
        raise
    except Exception as exc:
        logger.error("render audio failed: %s", type(exc).__name__)
        raise MediaError("audio_failed", _AUDIO_FAILED) from exc


def _audio_originals(audio_path: Path, detections: list[Detection]) -> dict[str, bytes]:
    wanted = [d for d in detections if d.type in _AUDIO_TYPES]
    extractor = get_audio_originals()
    if not wanted or extractor is None:
        return {}
    try:
        return extractor(str(audio_path), wanted)
    except (ValidationError, MediaError):
        raise
    except Exception as exc:
        logger.error("render audio originals failed: %s", type(exc).__name__)
        raise MediaError("audio_failed", _AUDIO_FAILED) from exc


def _same_file(source: Path, destination: Path) -> bool:
    try:
        if source.exists() and destination.exists():
            return source.samefile(destination)
    except OSError:
        pass
    return source.resolve() == destination.resolve()
