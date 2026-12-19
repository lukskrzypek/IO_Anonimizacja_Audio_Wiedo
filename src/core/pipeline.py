"""Szkielet pipeline: walidacja, rozdzielenie ścieżek, moduły, złożenie wyniku.

Zakres ``face`` (CONTRACTS v0.3 pkt g) to twarze i tablice. ``txt`` to tekst w kadrze
(OCR dopiero w tygodniu 3), ``audio`` to mowa i głos.

Uruchomienie z konsoli: ``python -m core.pipeline`` (katalog ``src`` na PYTHONPATH
albo instalacja edytowalna). Przy starcie woła ``core.bootstrap.register_all``.
To samo ma zrobić API w P5; ten moduł API nie importuje.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

from core.config import DEFAULT_PROFILE, ENV_PROFILE, JobConfig, ProfileConfig, load_profile
from core.errors import MediaError, ValidationError
from core.media import mux, probe_audio, split_streams
from core.registry import (
    get_audio,
    get_audio_originals,
    get_video,
    is_audio_stub,
    is_video_stub,
    plates_active,
    text_active,
)
from core.restore import check_job_id, save_originals
from core.types import Detection
from core.validation import validate_media

perf_logger = logging.getLogger("perf")

_VIDEO_SCOPE = frozenset({"face", "txt"})


_SAME_PATH = "Plik wynikowy nie może być tym samym plikiem co plik wejściowy."
_VIDEO_FAILED = "Nie udało się przetworzyć obrazu. Zadanie przerwano, plik wynikowy nie powstał."
_AUDIO_FAILED = "Nie udało się przetworzyć dźwięku. Zadanie przerwano, plik wynikowy nie powstał."
_AUDIO_TYPES = frozenset({"speech_pii", "voice"})

_T = TypeVar("_T")


def _guarded(code: str, message_pl: str, call: Callable[[], _T]) -> _T:
    """Wywołuje moduł; obcy wyjątek staje się ``MediaError`` po polsku (bez treści materiału).

    ``ValidationError`` i ``MediaError`` z modułu przechodzą bez zmian.
    """
    try:
        return call()
    except (ValidationError, MediaError):
        raise
    except Exception as exc:
        logging.getLogger(__name__).error("stage failed: %s", type(exc).__name__)
        raise MediaError(code, message_pl) from exc


@dataclass(frozen=True)
class PipelineResult:
    """Plik wynikowy, wykrycia, czasy etapów w sekundach i ostrzeżenia o atrapach.

    ``warnings`` nie jest puste, gdy zakres prosi o moduł, którego jeszcze nie ma
    (na przykład ``txt_inactive``) albo który jest atrapą (``video_stub``,
    ``audio_stub``, ``plates_inactive``). Kolejność jest stała.
    """

    output_path: Path
    detections: tuple[Detection, ...]
    timings: dict[str, float]
    warnings: list[str]
    # det_id -> WAV z oryginalnym fragmentem (A3.2: tylko zebrane w pamięci; zapis robi A3.3)
    original_audio: dict[str, bytes] = field(default_factory=dict)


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


def pipeline_warnings(scope: tuple[str, ...]) -> list[str]:
    """Ostrzeżenia dla zakresu, niezależnie od tego, czy plik ma obraz albo dźwięk.

    ``face`` obejmuje tablice: brak wag albo atrapa wideo daje ``plates_inactive``.
    ``txt`` daje ``txt_inactive``, gdy moduł wideo jest atrapą albo model tekstu
    nie jest załadowany.
    """
    selected = set(scope)
    found: list[str] = []
    video_needed = bool(selected & _VIDEO_SCOPE)
    if video_needed and is_video_stub():
        found.append("video_stub")
    if "face" in selected and (is_video_stub() or not plates_active()):
        found.append("plates_inactive")
    if "audio" in selected and is_audio_stub():
        found.append("audio_stub")
    if "txt" in selected and (is_video_stub() or not text_active()):
        found.append("txt_inactive")
    return found


def run_pipeline(
    input_path: str | Path,
    config: JobConfig,
    profile: ProfileConfig | None = None,
    output_path: str | Path | None = None,
    job_id: str | None = None,
    on_stage: Callable[[str], None] | None = None,
) -> PipelineResult:
    """Przepuszcza plik przez walidację, moduły z rejestru i złożenie wyniku.

    Z ``job_id`` (``job_`` + 12 znaków hex) pipeline zapisuje też zaszyfrowane oryginalne
    fragmenty i manifest (``save_originals``, etap ``save_originals`` w ``timings``), żeby
    ``restore_original`` mogło je odzyskać. Bez ``job_id`` nic nie jest zapisywane.

    Wideo startuje tylko przy zakresie ``face`` (twarze i tablice) albo ``txt``,
    audio tylko przy ``audio``. Pominięty etap zostawia ścieżkę bez zmian.
    Etapy idą po kolei, nie naraz. Ta sama ścieżka wejścia i wyjścia jest odrzucana
    zanim powstanie katalog roboczy.
    """
    active = profile if profile is not None else load_profile()
    profile_name = os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    source = Path(input_path)
    if job_id is not None:
        check_job_id(job_id)
    destination = _destination(source, active, output_path)
    if _same_file(source, destination):
        raise ValidationError("output_same_as_input", _SAME_PATH)
    timings: dict[str, float] = {}

    def notify(stage: str) -> None:
        if on_stage is not None:
            on_stage(stage)

    active.data_dir.mkdir(parents=True, exist_ok=True)
    output_dir_existed = destination.parent.exists()
    partial = destination.with_name(f".{destination.stem}.partial{destination.suffix}")

    try:
        with tempfile.TemporaryDirectory(prefix="job-", dir=active.data_dir) as raw_workdir:
            workdir = Path(raw_workdir)
            notify("validate")
            with timed("validate", timings, profile_name):
                info = validate_media(source)
            notify("split")
            with timed("split", timings, profile_name):
                video_path, audio_path = split_streams(info, workdir)
            audio_params = probe_audio(source) if audio_path is not None else None

            detections: list[Detection] = []
            audio_detections: list[Detection] = []
            original_audio: dict[str, bytes] = {}
            video_out = video_path
            audio_out = audio_path
            if video_path is not None and _VIDEO_SCOPE.intersection(config.scope):
                video_out = workdir / f"video_processed{video_path.suffix}"
                processor = get_video()
                notify("video")
                with timed("video", timings, profile_name):
                    detections.extend(
                        _guarded(
                            "video_failed",
                            _VIDEO_FAILED,
                            lambda: processor(str(video_path), str(video_out), config),
                        )
                    )
            if audio_path is not None and "audio" in config.scope:
                audio_out = workdir / "audio_processed.wav"
                audio_processor = get_audio()
                notify("audio")
                with timed("audio", timings, profile_name):
                    audio_detections = _guarded(
                        "audio_failed",
                        _AUDIO_FAILED,
                        lambda: audio_processor(str(audio_path), str(audio_out), config),
                    )
                detections.extend(audio_detections)
                original_audio = _collect_original_audio(audio_path, audio_detections)

            notify("mux")
            with timed("mux", timings, profile_name):
                mux(
                    video_out,
                    audio_out,
                    partial,
                    container=info.container,
                    audio_params=audio_params,
                )
            if job_id is not None:
                notify("save_originals")
                with timed("save_originals", timings, profile_name):
                    save_originals(
                        job_id,
                        source,
                        detections,
                        destination,
                        audio_originals=original_audio,
                        audio_params=audio_params,
                    )
            partial.replace(destination)
    except BaseException:
        partial.unlink(missing_ok=True)
        _remove_empty_new_dir(destination.parent, output_dir_existed)
        raise
    ordered = tuple(sorted(detections, key=lambda item: (item.start_ms, item.id)))
    return PipelineResult(
        output_path=destination,
        detections=ordered,
        timings=dict(timings),
        warnings=pipeline_warnings(config.scope),
        original_audio=original_audio,
    )


def _collect_original_audio(audio_path: Path, found: list[Detection]) -> dict[str, bytes]:
    """Oryginalne fragmenty dla detekcji audio (tylko w pamięci; zapis to A3.3)."""
    wanted = [item for item in found if item.type in _AUDIO_TYPES]
    extractor = get_audio_originals()
    if not wanted or extractor is None:
        return {}
    segments = _guarded("audio_failed", _AUDIO_FAILED, lambda: extractor(str(audio_path), wanted))
    logging.getLogger(__name__).info(
        "original audio segments collected: count=%d bytes=%d",
        len(segments),
        sum(len(blob) for blob in segments.values()),
    )
    return segments


def _remove_empty_new_dir(directory: Path, existed: bool) -> None:
    """Katalog wyjściowy utworzony przez to zadanie znika, gdy zadanie się nie powiodło."""
    if existed:
        return
    try:
        directory.rmdir()
    except OSError:
        pass


def _destination(source: Path, profile: ProfileConfig, output_path: str | Path | None) -> Path:
    if output_path is not None:
        return Path(output_path)
    return profile.output_dir / f"{source.stem}_anonymized{source.suffix}"


def _same_file(source: Path, destination: Path) -> bool:
    try:
        if source.exists() and destination.exists():
            return source.samefile(destination)
    except OSError:
        pass
    return source.resolve() == destination.resolve()


def main(argv: list[str] | None = None) -> int:
    """Punkt wejścia ``python -m core.pipeline``. Rejestruje moduły i przetwarza jeden plik."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(description="Anonimizacja jednego pliku audio-wideo.")
    parser.add_argument("input_path", help="plik MP4, MOV albo MP3")
    parser.add_argument("output_path", help="plik wynikowy (inna ścieżka niż wejście)")
    parser.add_argument(
        "--scope",
        nargs="+",
        required=True,
        choices=("face", "txt", "audio"),
        help="face = twarze i tablice; txt = tekst w kadrze; audio = mowa i głos",
    )
    args = parser.parse_args(argv)
    from core.bootstrap import register_all

    register_all()
    try:
        result = run_pipeline(
            args.input_path,
            JobConfig(scope=tuple(args.scope)),
            output_path=args.output_path,
        )
    except (ValidationError, MediaError) as exc:
        print(exc.message_pl, file=sys.stderr)
        return 1
    if result.warnings:
        print("ostrzezenia: " + ", ".join(result.warnings))
    else:
        print("ostrzezenia: brak")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
