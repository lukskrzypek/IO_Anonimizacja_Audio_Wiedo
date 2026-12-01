"""Szkielet pipeline: walidacja, rozdzielenie ścieżek, moduły, złożenie wyniku."""

from __future__ import annotations

import logging
import os
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from core.config import DEFAULT_PROFILE, ENV_PROFILE, JobConfig, ProfileConfig, load_profile
from core.errors import MediaError
from core.media import mux, split_streams
from core.registry import get_audio, get_video
from core.types import Detection
from core.validation import validate_media

perf_logger = logging.getLogger("perf")

_VIDEO_SCOPE = frozenset({"face", "txt"})


@dataclass(frozen=True)
class PipelineResult:
    """Plik wynikowy, wykrycia z obu modułów i czasy etapów w sekundach."""

    output_path: Path
    detections: tuple[Detection, ...]
    timings: dict[str, float]


@contextmanager
def timed(stage: str, timings: dict[str, float], profile_name: str) -> Iterator[None]:
    """Mierzy etap i zapisuje go w logu ``perf`` bez ścieżek i treści materiału."""
    started = time.perf_counter()
    try:
        yield
    finally:
        elapsed = time.perf_counter() - started
        timings[stage] = elapsed
        perf_logger.info(
            "perf stage=%s seconds=%.6f profile=%s",
            stage,
            elapsed,
            profile_name,
        )


def run_pipeline(
    input_path: str | Path,
    config: JobConfig,
    profile: ProfileConfig | None = None,
    output_path: str | Path | None = None,
) -> PipelineResult:
    """Przepuszcza plik przez walidację, atrapy modułów i złożenie wyniku.

    Wideo startuje tylko przy zakresie ``face`` albo ``txt``, audio tylko przy ``audio``.
    Pominięty etap zostawia ścieżkę bez zmian. Etapy idą po kolei, nie naraz.
    """
    active = profile if profile is not None else load_profile()
    profile_name = os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    source = Path(input_path)
    destination = _destination(source, active, output_path)
    timings: dict[str, float] = {}
    active.data_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="job-", dir=active.data_dir) as raw_workdir:
        workdir = Path(raw_workdir)
        with timed("validate", timings, profile_name):
            info = validate_media(source)
        with timed("split", timings, profile_name):
            video_path, audio_path = split_streams(info, workdir)

        detections: list[Detection] = []
        video_out = video_path
        audio_out = audio_path
        if video_path is not None and _VIDEO_SCOPE.intersection(config.scope):
            video_out = workdir / f"video_processed{video_path.suffix}"
            with timed("video", timings, profile_name):
                detections.extend(get_video()(str(video_path), str(video_out), config))
        if audio_path is not None and "audio" in config.scope:
            audio_out = workdir / "audio_processed.wav"
            with timed("audio", timings, profile_name):
                detections.extend(get_audio()(str(audio_path), str(audio_out), config))

        with timed("mux", timings, profile_name):
            try:
                mux(
                    video_out,
                    audio_out,
                    destination,
                    container=info.container,
                )
            except MediaError:
                destination.unlink(missing_ok=True)
                raise

    ordered = tuple(sorted(detections, key=lambda item: (item.start_ms, item.id)))
    return PipelineResult(
        output_path=destination,
        detections=ordered,
        timings=dict(timings),
    )


def _destination(source: Path, profile: ProfileConfig, output_path: str | Path | None) -> Path:
    if output_path is not None:
        return Path(output_path)
    return profile.output_dir / f"{source.stem}_anonymized{source.suffix}"
