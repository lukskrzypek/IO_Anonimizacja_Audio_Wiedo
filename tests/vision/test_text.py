"""Detekcja tekstu w kadrze (FR-05): postprocessing DB, harmonogram, cięcia, ostrzeżenia, klipy.

Testy z prawdziwym modelem (``models/text_detection_en_ppocrv3_2023may.onnx``) są pomijane,
gdy pliku brak (``python scripts/download_models.py --profile dev``). Recall na klipach
syntetycznych jest testem regresji, nie dowodem na cel 95% FR-05 (brak zbioru testowego).
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pytest

pytest.importorskip("cv2")

import cv2  # noqa: E402
import text_clips as tc  # noqa: E402

from core.config import JobConfig, load_profile  # noqa: E402
from core.pipeline import pipeline_warnings  # noqa: E402
from core.registry import (  # noqa: E402
    register_video,
    set_plates_active,
    set_text_active,
    stub_process_video,
)
from core.types import Detection  # noqa: E402
from vision import video  # noqa: E402
from vision.detectors import DbTextDetector, build_detectors, db_postprocess  # noqa: E402
from vision.scene import SceneChangeDetector  # noqa: E402
from vision.settings import load_vision_settings, settings_from_dict  # noqa: E402
from vision.video import SegmentBuilder, detect_video, process_video  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not tc.ffmpeg_available(), reason="Brak ffmpeg albo czcionki.")


def _model_ready() -> bool:
    return load_vision_settings("dev").text_model_path.is_file()


needs_model = pytest.mark.skipif(not _model_ready(), reason="Brak modelu tekstu (download_models).")


def _det(kind: str, bbox: tuple[float, float, float, float], t_ms: int = 0) -> Detection:
    return Detection(
        id="x",
        type=kind,
        start_ms=t_ms,
        end_ms=t_ms,
        bbox=bbox,
        track_id=None,
        confidence=0.9,
        label=None,
        status="auto",
    )


@pytest.fixture(autouse=True)
def _registry_default() -> Iterator[None]:
    register_video(stub_process_video)
    set_plates_active(lambda: False)
    set_text_active(lambda: False)
    yield
    register_video(stub_process_video)
    set_plates_active(lambda: False)
    set_text_active(lambda: False)


# --- postprocessing DB ------------------------------------------------------------


def _prob_with_block(x1: int, y1: int, x2: int, y2: int, value: float) -> np.ndarray[Any, Any]:
    prob = np.zeros((128, 256), dtype=np.float32)
    prob[y1:y2, x1:x2] = value
    return prob


def test_db_postprocess_finds_block_and_unclips() -> None:
    boxes, scores = db_postprocess(_prob_with_block(40, 50, 140, 70, 0.9), 0.3, 0.5, 1.6, 6)
    assert boxes.shape == (1, 4) and scores.shape == (1,)
    x1, y1, x2, y2 = boxes[0]
    assert x1 < 40 and y1 < 50 and x2 > 140 - 1 and y2 > 70 - 1  # rozszerzony wokół bloku
    assert scores[0] == pytest.approx(0.9, abs=1e-3)


def test_db_postprocess_rejects_low_score_and_tiny_blocks() -> None:
    weak = _prob_with_block(40, 50, 140, 70, 0.4)  # powyżej progu binaryzacji, poniżej box_thresh
    assert len(db_postprocess(weak, 0.3, 0.5, 1.6, 6)[0]) == 0
    tiny = _prob_with_block(40, 50, 41, 51, 0.9)
    assert len(db_postprocess(tiny, 0.3, 0.5, 1.0, 6)[0]) == 0
    assert db_postprocess(np.zeros((32, 32), np.float32), 0.3, 0.5, 1.6, 6)[0].shape == (0, 4)


def test_db_postprocess_clips_to_map() -> None:
    boxes, _ = db_postprocess(_prob_with_block(0, 0, 60, 30, 0.9), 0.3, 0.5, 2.0, 6)
    assert boxes.min() >= 0 and boxes[0, 2] <= 256 and boxes[0, 3] <= 128


# --- ustawienia ---------------------------------------------------------------------


def test_profiles_have_text_settings() -> None:
    dev, gpu = load_vision_settings("dev"), load_vision_settings("gpu")
    assert dev.text_det_side % 32 == 0 and gpu.text_det_side % 32 == 0
    assert dev.text_detect_every_n_frames > gpu.text_detect_every_n_frames >= 1
    assert dev.text_model_path.name.endswith(".onnx")


@pytest.mark.parametrize(
    "bad",
    [
        {"text_det_side": 970},
        {"text_det_side": 0},
        {"text_thresh": 1.0},
        {"text_box_thresh": 0.0},
        {"text_unclip_ratio": 0.5},
        {"text_tiling": "kiedys"},
        {"text_detect_every_n_frames": 0},
        {"scene_change_threshold": 0.0},
        {"scene_change_min_gap_ms": -1},
    ],
)
def test_bad_text_settings_are_rejected(bad: dict[str, Any]) -> None:
    from core.config import ConfigError

    with pytest.raises(ConfigError):
        settings_from_dict(bad)


# --- zmiana sceny ---------------------------------------------------------------------


def _solid(value: int, size: tuple[int, int] = (320, 180)) -> np.ndarray[Any, Any]:
    return np.full((size[1], size[0], 3), value, dtype=np.uint8)


def test_scene_change_ignores_noise_and_triggers_on_cut() -> None:
    rng = np.random.default_rng(0)
    scene = SceneChangeDetector(threshold=0.12, min_gap_ms=200)
    base = _solid(100)
    assert scene.update(base, 0) is False  # pierwsza klatka
    for i in range(1, 10):
        noisy = np.clip(base + rng.integers(-5, 6, base.shape), 0, 255).astype(np.uint8)
        assert scene.update(noisy, i * 33) is False
    assert scene.update(_solid(230), 400) is True  # ostre cięcie


def test_scene_change_respects_min_gap() -> None:
    scene = SceneChangeDetector(threshold=0.12, min_gap_ms=300)
    scene.update(_solid(0), 0)
    assert scene.update(_solid(255), 100) is True
    assert scene.update(_solid(0), 200) is False  # za wcześnie po poprzednim wyzwoleniu
    assert scene.update(_solid(255), 500) is True


# --- odcinki tekstu ----------------------------------------------------------------------


def test_text_segment_survives_sparse_sampling() -> None:
    builder = SegmentBuilder(
        hold_ms=100, stride_ms=100, merge_iou=0.3, kind_stride_ms={"text": 500}
    )
    box = (0.1, 0.1, 0.3, 0.1)
    for t_ms in (0, 500, 1000):  # tekst co 500 ms, hold 100 ms nie może przerwać odcinka
        builder.add_frame(t_ms, [_det("text", box, t_ms)])
    result = builder.finish()
    assert len(result) == 1
    assert (result[0].start_ms, result[0].end_ms) == (0, 1500)


def test_scene_cut_ends_text_segment_before_cut() -> None:
    builder = SegmentBuilder(
        hold_ms=100, stride_ms=100, merge_iou=0.3, kind_stride_ms={"text": 500}
    )
    builder.add_frame(0, [_det("text", (0.1, 0.1, 0.3, 0.1))])
    builder.add_frame(0, [_det("face", (0.5, 0.5, 0.1, 0.1))])
    builder.cut(300, "text")  # cięcie sceny: tekst z poprzedniej sceny kończy się przed 300
    builder.add_frame(300, [_det("text", (0.1, 0.1, 0.3, 0.1), 300)])
    result = builder.finish()
    texts = sorted((d for d in result if d.type == "text"), key=lambda d: d.start_ms)
    assert len(texts) == 2
    assert texts[0].end_ms == 299 and texts[1].start_ms == 300
    face = next(d for d in result if d.type == "face")
    assert face.end_ms == 100  # cięcie nie rusza innych rodzajów


# --- harmonogram detect_video ---------------------------------------------------------------


class _Recorder:
    def __init__(self, kind: str) -> None:
        self.type = kind
        self.times: list[int] = []

    def detect(self, frame: np.ndarray[Any, Any], t_ms: int = 0) -> list[Detection]:
        self.times.append(t_ms)
        return [_det(self.type, (0.1, 0.1, 0.4, 0.2), t_ms)]


@pytest.fixture(scope="module")
def two_scene_clip(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("Brak ffmpeg albo ffprobe na PATH.")
    path = tmp_path_factory.mktemp("text_media") / "scenes.mp4"
    graph = (
        "color=c=red:s=160x90:r=10:d=1[a];color=c=blue:s=160x90:r=10:d=1[b];"
        "[a][b]concat=n=2:v=1:a=0[v]"
    )
    completed = subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-filter_complex", graph,
         "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
         str(path)],
        capture_output=True,
        check=False,
    )  # fmt: skip
    if completed.returncode != 0:
        pytest.skip("Nie udało się wygenerować klipu.")
    return path


def test_text_detector_runs_every_n_frames_and_on_scene_cut(two_scene_clip: Path) -> None:
    settings = settings_from_dict(
        {
            "text_detect_every_n_frames": 4,
            "scene_change_threshold": 0.12,
            "scene_change_min_gap_ms": 200,
        }
    )
    text, face = _Recorder("text"), _Recorder("face")
    result = detect_video(str(two_scene_clip), [text, face], settings)
    assert text.times == [0, 400, 800, 1000, 1200, 1600]  # co 4 klatki + cięcie w 1000 ms
    assert len(face.times) == 20  # twarze: harmonogram bez zmian (każda klatka)
    texts = sorted((d for d in result if d.type == "text"), key=lambda d: d.start_ms)
    assert [(d.start_ms, d.end_ms) for d in texts] == [(0, 999), (1000, 2000)]


def test_without_text_detector_scene_detection_is_off(two_scene_clip: Path) -> None:
    settings = settings_from_dict({})
    face = _Recorder("face")
    detect_video(str(two_scene_clip), [face], settings)
    assert len(face.times) == 20


# --- atrapa i ostrzeżenia ------------------------------------------------------------------------


def test_text_detector_without_model_is_stub(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    settings = settings_from_dict({"text_model_path": str(tmp_path / "brak.onnx")})
    detector = DbTextDetector(settings, load_profile("dev"), "dev")
    assert detector.is_stub
    with caplog.at_level(logging.WARNING):
        assert detector.detect(_solid(0), 0) == []
        assert detector.detect(_solid(0), 33) == []
    assert sum("ATRAPA detektora tekstu" in r.message for r in caplog.records) == 1  # raz


def test_txt_inactive_only_when_model_not_loaded() -> None:
    scope = ("txt",)
    assert pipeline_warnings(scope) == ["video_stub", "txt_inactive"]  # atrapa wideo
    register_video(lambda i, o, c: [])  # prawdziwy moduł (podstawiony), ale bez modelu
    assert pipeline_warnings(scope) == ["txt_inactive"]
    set_text_active(lambda: True)
    assert pipeline_warnings(scope) == []
    set_text_active(lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    assert pipeline_warnings(scope) == ["txt_inactive"]  # błąd sondy = atrapa


@needs_model
def test_text_weights_ready_with_repo_model() -> None:
    from vision.detectors import text_weights_ready

    assert text_weights_ready() is True


def test_txt_scope_builds_text_detector_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    seen: list[list[str]] = []

    def fake_detect(path: str, detectors: list[Any], *_a: Any, **_k: Any) -> list[Detection]:
        seen.append([d.type for d in detectors])
        return []

    monkeypatch.setattr(video, "detect_video", fake_detect)
    monkeypatch.setattr(video, "mask_video", lambda *a, **k: 0)
    built = {"face": _Recorder("face"), "plate": _Recorder("plate"), "text": _Recorder("text")}
    monkeypatch.setattr(video, "build_detectors", lambda *a, **k: built)
    process_video("in.mp4", "out.mp4", JobConfig(scope=("txt",)))
    process_video("in.mp4", "out.mp4", JobConfig(scope=("face",)))
    process_video("in.mp4", "out.mp4", JobConfig(scope=("face", "txt")))
    assert seen == [["text"], ["face", "plate"], ["face", "plate", "text"]]


# --- klipy z napisami (prawdziwy model) ----------------------------------------------------------


@pytest.fixture(scope="module")
def text_detector() -> DbTextDetector:
    detector = build_detectors("dev")["text"]
    assert isinstance(detector, DbTextDetector)
    return detector


def _boxes_px(
    detections: list[Detection], width: int, height: int
) -> list[tuple[int, int, int, int]]:
    out = []
    for item in detections:
        assert item.bbox is not None
        x, y, w, h = item.bbox
        out.append((int(x * width), int(y * height), int((x + w) * width), int((y + h) * height)))
    return out


@pytest.mark.slow
@needs_ffmpeg
@needs_model
@pytest.mark.parametrize(("width", "height", "scale"), [(1280, 720, 1.0), (1920, 1080, 1.5)])
def test_recall_on_synthetic_frames(
    text_detector: DbTextDetector, width: int, height: int, scale: float
) -> None:
    items = tc.standard_items(scale)
    frame = tc.render_frame(width, height, items)
    detections = text_detector.detect(frame, 0)
    boxes = _boxes_px(detections, width, height)
    found = 0
    for item in items:
        truth = tc.ground_truth(width, height, item)
        if tc.coverage(truth, boxes) >= 0.9:
            found += 1
    # regresja na syntetyku (7 napisów, PL i EN, 12–110 px); to NIE jest pomiar FR-05
    assert found >= 6, f"pokryto {found}/{len(items)} napisów"
    assert all(d.type == "text" and d.label is None for d in detections)  # bez odczytu treści


@pytest.mark.slow
@needs_ffmpeg
@needs_model
def test_process_video_masks_static_and_scrolling_text(tmp_path: Path) -> None:
    width, height, speed = 1280, 720, 100
    items = [
        tc.TextItem("Zażółć gęślą jaźń", 40, 300, 100),
        tc.TextItem("Breaking news: scrolling", 48, 600, 450),
    ]
    clip = tmp_path / "text.mp4"
    tc.make_clip(clip, width, height, items[:1], seconds=2)
    out = tmp_path / "masked.mp4"
    env_settings = settings_from_dict({"text_detect_every_n_frames": 2})
    # jawne ustawienia: te same co w process_video, tylko częstsze próbkowanie
    detections = detect_video(
        str(clip), [build_detectors("dev", env_settings)["text"]], env_settings
    )
    assert detections, "nie wykryto napisu"
    assert all(d.type == "text" for d in detections)
    video.mask_video(str(clip), str(out), detections, env_settings)
    before, after = _read_frame(clip, 5), _read_frame(out, 5)
    truth = tc.ground_truth(width, height, items[0])
    x1, y1, x2, y2 = truth
    inside = np.abs(before[y1:y2, x1:x2].astype(int) - after[y1:y2, x1:x2].astype(int)).mean()
    assert inside > 8  # napis zamaskowany (pikselizacja zmienia obszar)
    # napis przesuwający się
    moving = tmp_path / "moving.mp4"
    tc.make_clip(moving, width, height, items[1:], seconds=3, scroll_px_per_s=speed)
    moving_dets = detect_video(
        str(moving), [build_detectors("dev", env_settings)["text"]], env_settings
    )
    gt = tc.ground_truth(width, height, items[1])
    covered = 0
    for frame_index in range(0, 30, 3):
        t_ms = frame_index * 100
        shift = int(speed * t_ms / 1000)
        shifted = (gt[0] - shift, gt[1], gt[2] - shift, gt[3])
        active = [d for d in moving_dets if d.start_ms <= t_ms <= d.end_ms]
        if tc.coverage(_clip_x(shifted, width), _boxes_px(active, width, height)) >= 0.9:
            covered += 1
    assert covered >= 9, f"zamaskowano {covered}/10 próbkowanych klatek"


def _clip_x(box: tuple[int, int, int, int], width: int) -> tuple[int, int, int, int]:
    return max(0, box[0]), box[1], min(width, box[2]), box[3]


def _read_frame(path: Path, index: int) -> np.ndarray[Any, Any]:
    capture = cv2.VideoCapture(str(path))
    try:
        for _ in range(index):
            capture.read()
        ok, frame = capture.read()
        assert ok
        return np.asarray(frame)
    finally:
        capture.release()


@pytest.mark.slow
@needs_ffmpeg
@needs_model
def test_4k_frame_uses_tiles_and_logs_perf(
    text_detector: DbTextDetector, caplog: pytest.LogCaptureFixture
) -> None:
    width, height = 3840, 2160
    items = tc.standard_items(3.0)
    frame = tc.render_frame(width, height, items)
    with caplog.at_level(logging.INFO, logger="perf"):
        detections = text_detector.detect(frame, 0)
    line = next(r.getMessage() for r in caplog.records if "stage=detect_text" in r.getMessage())
    assert "width=3840" in line and "tiles=" in line and "tiles=0" not in line
    boxes = _boxes_px(detections, width, height)
    covered = sum(tc.coverage(tc.ground_truth(width, height, item), boxes) >= 0.9 for item in items)
    assert covered >= 6
    assert "Zażółć" not in line  # log nie zawiera treści
