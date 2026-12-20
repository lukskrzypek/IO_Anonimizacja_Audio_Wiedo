"""A3.2: mux z parametrami audio, różnica długości, błędy modułów, oryginały, klip demo (E2E)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from core.config import JobConfig
from core.errors import MediaError
from core.media import probe_audio
from core.pipeline import pipeline_warnings, run_pipeline
from core.registry import register_audio, register_audio_originals, register_video
from core.types import Detection
from tests.test_pipeline import (  # noqa: F401  (fixtury autouse i clip)
    _copy_media,
    _profile,
    _registry_defaults,
    clip,
)

pytestmark = pytest.mark.slow

ROOT = Path(__file__).resolve().parents[1]
MAX_AV_DIFF_S = 0.040


def _durations(path: Path) -> dict[str, float]:
    completed = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json",
         str(path)],
        capture_output=True,
        check=True,
    )  # fmt: skip
    streams = json.loads(completed.stdout)["streams"]
    return {item["codec_type"]: float(item["duration"]) for item in streams}


def _speech_found() -> Detection:
    return Detection(
        id="det_audio_1",
        type="speech_pii",
        start_ms=1500,
        end_ms=2200,
        bbox=None,
        track_id=None,
        confidence=0.8,
        label="phone",
        status="auto",
    )


def test_mux_keeps_audio_parameters_in_mp4(clip: dict[str, Path], tmp_path: Path) -> None:  # noqa: F811
    register_audio(_copy_media)
    result = run_pipeline(clip["mp4"], JobConfig(scope=("audio",)), _profile(tmp_path))
    before, after = probe_audio(clip["mp4"]), probe_audio(result.output_path)
    assert (after.codec, after.sample_rate, after.channels) == (
        before.codec,
        before.sample_rate,
        before.channels,
    )
    assert before.bit_rate is not None
    assert after.bit_rate is not None
    assert after.bit_rate == pytest.approx(before.bit_rate, rel=0.5)


def test_mux_keeps_mp3_bitrate(clip: dict[str, Path], tmp_path: Path) -> None:  # noqa: F811
    register_audio(_copy_media)
    result = run_pipeline(clip["mp3"], JobConfig(scope=("audio",)), _profile(tmp_path))
    before, after = probe_audio(clip["mp3"]), probe_audio(result.output_path)
    assert after.codec == "mp3"
    assert (after.sample_rate, after.channels) == (before.sample_rate, before.channels)
    assert before.bit_rate == 32000
    assert after.bit_rate == 32000


def test_audio_and_video_lengths_match_after_mux(
    clip: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    register_audio(_copy_media)
    register_video(_copy_media)
    result = run_pipeline(clip["mp4"], _full(), _profile(tmp_path))
    lengths = _durations(result.output_path)
    assert abs(lengths["video"] - lengths["audio"]) <= MAX_AV_DIFF_S


def _full() -> JobConfig:
    return JobConfig(scope=("face", "txt", "audio"))


def test_audio_failure_aborts_without_leftovers(
    clip: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    def broken(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
        raise RuntimeError("awaria ASR z danymi: Jan Kowalski")

    register_audio(broken)
    profile = _profile(tmp_path / "work")
    with pytest.raises(MediaError) as caught:
        run_pipeline(clip["mp4"], _full(), profile)
    assert caught.value.code == "audio_failed"
    assert "dźwięk" in caught.value.message_pl
    assert "Kowalski" not in caught.value.message_pl
    assert list(profile.data_dir.glob("job-*")) == []
    assert not profile.output_dir.exists()


def test_video_failure_keeps_existing_output_dir_clean(
    clip: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    def broken(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
        Path(output_path).write_bytes(b"polowa")
        raise RuntimeError("awaria wideo")

    register_video(broken)
    profile = _profile(tmp_path / "work")
    profile.output_dir.mkdir(parents=True)
    (profile.output_dir / "stary.mp4").write_bytes(b"x")
    with pytest.raises(MediaError) as caught:
        run_pipeline(clip["mp4"], _full(), profile)
    assert caught.value.code == "video_failed"
    assert [p.name for p in profile.output_dir.iterdir()] == ["stary.mp4"]
    assert list(profile.data_dir.glob("job-*")) == []


def test_mux_failure_leaves_no_partial_file(
    clip: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    def broken(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
        Path(output_path).write_bytes(b"to nie jest dzwiek")
        return []

    register_audio(broken)
    profile = _profile(tmp_path / "work")
    with pytest.raises(MediaError):
        run_pipeline(clip["mp4"], JobConfig(scope=("audio",)), profile)
    assert not profile.output_dir.exists()
    assert list(profile.data_dir.glob("job-*")) == []


def test_original_segments_are_collected_in_memory_only(
    clip: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, list[str]]] = []

    def process(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
        shutil.copyfile(input_path, output_path)
        return [_speech_found()]

    def extract(input_path: str, detections: list[Detection]) -> dict[str, bytes]:
        calls.append((input_path, [item.id for item in detections]))
        return {item.id: b"RIFF-oryginal" for item in detections}

    register_audio(process)
    register_audio_originals(extract)
    profile = _profile(tmp_path)
    result = run_pipeline(clip["mp4"], _full(), profile)
    assert result.original_audio == {"det_audio_1": b"RIFF-oryginal"}
    assert [item[1] for item in calls] == [["det_audio_1"]]
    assert sorted(p.name for p in profile.output_dir.iterdir()) == ["clip_10s_anonymized.mp4"]
    assert list(profile.data_dir.glob("job-*")) == []


def test_original_segments_skipped_without_audio_scope(
    clip: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    def extract(input_path: str, detections: list[Detection]) -> dict[str, bytes]:
        raise AssertionError("nie powinno być wołane")

    register_audio_originals(extract)
    result = run_pipeline(clip["mp4"], JobConfig(scope=("face",)), _profile(tmp_path))
    assert result.original_audio == {}


def test_original_segments_failure_aborts_job(
    clip: dict[str, Path],  # noqa: F811
    tmp_path: Path,
) -> None:
    def process(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
        shutil.copyfile(input_path, output_path)
        return [_speech_found()]

    def extract(input_path: str, detections: list[Detection]) -> dict[str, bytes]:
        raise OSError("dysk")

    register_audio(process)
    register_audio_originals(extract)
    profile = _profile(tmp_path / "work")
    with pytest.raises(MediaError) as caught:
        run_pipeline(clip["mp4"], _full(), profile)
    assert caught.value.code == "audio_failed"
    assert not profile.output_dir.exists()


# --- E2E na klipie demo (prawdziwe moduły, profil dev) ---------------------------------------

_DEMO = ROOT / "data" / "samples" / "demo_clip_pl.mp4"
_DEMO_NOTES = ROOT / "data" / "samples" / "annotations" / "demo_clip_pl.json"
_MODELS = ROOT / "models"


def _pcm(path: Path) -> np.ndarray:  # type: ignore[type-arg]
    completed = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le",
         "-"],
        capture_output=True,
        check=True,
    )  # fmt: skip
    return np.frombuffer(completed.stdout, dtype="<i2").astype(np.float64)


def _rms(samples: np.ndarray, start_ms: int, end_ms: int) -> float:  # type: ignore[type-arg]
    chunk = samples[start_ms * 16 : end_ms * 16]
    return float(np.sqrt(np.mean(chunk**2))) if len(chunk) else 0.0


def _frame(path: Path, second: float) -> np.ndarray:  # type: ignore[type-arg]
    import cv2

    capture = cv2.VideoCapture(str(path))
    capture.set(cv2.CAP_PROP_POS_MSEC, second * 1000)
    ok, image = capture.read()
    capture.release()
    assert ok
    return np.asarray(image)


@pytest.fixture(scope="module")
def demo_run(tmp_path_factory: pytest.TempPathFactory) -> dict[str, object]:
    if not _DEMO.is_file() or not _DEMO_NOTES.is_file():
        pytest.skip("Brak klipu demo: uruchom scripts/make_demo_clip.py.")
    if not (_MODELS / "text_detection_en_ppocrv3_2023may.onnx").is_file():
        pytest.skip("Brak modelu tekstu: scripts/download_models.py.")
    if not (_MODELS / "models--Systran--faster-whisper-base").is_dir():
        pytest.skip("Brak modelu ASR base: scripts/download_models.py base.")
    sys.path.insert(0, str(ROOT / "src"))
    previous = {key: os.environ.get(key) for key in ("APP_PROFILE", "ANON_AUDIO_MODEL_DIR")}
    os.environ["APP_PROFILE"] = "dev"
    os.environ["ANON_AUDIO_MODEL_DIR"] = str(_MODELS)
    try:
        from core.bootstrap import register_all

        status = register_all()
        if not (status["video"] and status["audio"]):
            pytest.skip("Moduł wideo albo audio jest atrapą w tym środowisku.")
        root = tmp_path_factory.mktemp("demo_e2e")
        result = run_pipeline(_DEMO, _full(), _profile(root), root / "demo_out.mp4")
        expected_warnings = pipeline_warnings(("face", "txt", "audio"))
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    notes = json.loads(_DEMO_NOTES.read_text(encoding="utf-8"))
    return {"result": result, "notes": notes, "expected_warnings": expected_warnings}


def test_demo_warnings_match_module_state(demo_run: dict[str, object]) -> None:
    result = demo_run["result"]
    # stan modułów z chwili przebiegu (rejestr jest czyszczony między testami)
    assert result.warnings == demo_run["expected_warnings"]  # type: ignore[attr-defined]
    for stub in ("video_stub", "audio_stub", "txt_inactive"):
        assert stub not in result.warnings  # type: ignore[attr-defined]


def test_demo_pii_fragments_are_silenced(demo_run: dict[str, object]) -> None:
    result = demo_run["result"]
    notes = demo_run["notes"]
    speech = [d for d in result.detections if d.type == "speech_pii"]  # type: ignore[attr-defined]
    assert speech, "ASR nie znalazł żadnych danych osobowych w nagraniu TTS"
    pii = notes["pii_sentences"]  # type: ignore[index]
    for item in speech:
        assert any(
            s["start_ms"] - 600 <= item.start_ms and item.end_ms <= s["end_ms"] + 600 for s in pii
        )
    original = _pcm(_DEMO)
    anonymized = _pcm(result.output_path)  # type: ignore[attr-defined]
    for item in speech:
        inner = (item.start_ms + 150, item.end_ms - 150)
        assert _rms(original, *inner) > 300
        assert _rms(anonymized, *inner) < 0.1 * _rms(original, *inner)
    assert result.original_audio.keys() >= {d.id for d in speech}  # type: ignore[attr-defined]


def test_demo_text_regions_are_masked(demo_run: dict[str, object]) -> None:
    result = demo_run["result"]
    notes = demo_run["notes"]
    for overlay in notes["texts"]:  # type: ignore[index]
        middle = (overlay["start_ms"] + overlay["end_ms"]) / 2
        x1, y1, x2, y2 = overlay["box_px"]
        covering = [
            d
            for d in result.detections  # type: ignore[attr-defined]
            if d.type == "text" and d.start_ms <= middle <= d.end_ms and d.bbox is not None
        ]
        covered = np.zeros((y2 - y1, x2 - x1), dtype=bool)
        for d in covering:
            bx, by, bw, bh = d.bbox
            left, top = int(bx * 1280), int(by * 720)
            right, bottom = int((bx + bw) * 1280), int((by + bh) * 720)
            covered[
                max(top - y1, 0) : max(bottom - y1, 0), max(left - x1, 0) : max(right - x1, 0)
            ] = True
        assert covered.mean() >= 0.9, overlay["text"]
        original = _frame(_DEMO, middle / 1000)[y1:y2, x1:x2].astype(np.int32)
        masked = _frame(result.output_path, middle / 1000)[y1:y2, x1:x2].astype(np.int32)  # type: ignore[attr-defined]
        assert np.abs(original - masked).mean() > 20


def test_demo_output_lengths_and_audio_params(demo_run: dict[str, object]) -> None:
    result = demo_run["result"]
    lengths = _durations(result.output_path)  # type: ignore[attr-defined]
    assert abs(lengths["video"] - lengths["audio"]) <= MAX_AV_DIFF_S
    before, after = probe_audio(_DEMO), probe_audio(result.output_path)  # type: ignore[attr-defined]
    assert (after.codec, after.sample_rate, after.channels) == (
        before.codec,
        before.sample_rate,
        before.channels,
    )
