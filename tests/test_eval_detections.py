"""Ewaluacja detekcji: IoU, precision/recall i zapis tabeli."""

from __future__ import annotations

import json
from pathlib import Path

import eval_detections
import pytest

from core.errors import ValidationError
from core.types import Detection


def _detection(
    det_id: str,
    det_type: str,
    start_ms: int,
    end_ms: int,
    bbox: tuple[float, float, float, float] | None,
) -> Detection:
    return Detection(
        id=det_id,
        type=det_type,
        start_ms=start_ms,
        end_ms=end_ms,
        bbox=bbox,
        track_id=None,
        confidence=1.0,
        label=None,
        status="manual",
    )


def test_bbox_iou_identical_and_disjoint() -> None:
    box = (0.1, 0.2, 0.3, 0.4)
    assert eval_detections.bbox_iou(box, box) == pytest.approx(1.0)
    assert eval_detections.bbox_iou(box, (0.5, 0.5, 0.1, 0.1)) == 0.0


def test_bbox_iou_partial_overlap() -> None:
    left = (0.0, 0.0, 0.2, 0.2)
    right = (0.1, 0.0, 0.2, 0.2)
    assert eval_detections.bbox_iou(left, right) == pytest.approx(1 / 3)


def test_match_keeps_iou_at_threshold_and_drops_below() -> None:
    truth = [_detection("t", "face", 0, 1000, (0.0, 0.0, 0.2, 0.2))]
    at_threshold = [_detection("p", "face", 0, 1000, (0.0, 0.0, 0.1, 0.2))]
    below = [_detection("p", "face", 0, 1000, (0.0, 0.0, 0.099, 0.2))]
    assert eval_detections.match_detections(truth, at_threshold) == [(0, 0)]
    assert eval_detections.match_detections(truth, below) == []


def test_match_requires_same_type_and_shared_time() -> None:
    truth = [_detection("t", "face", 0, 1000, (0.0, 0.0, 0.2, 0.2))]
    other_type = [_detection("p", "plate", 0, 1000, (0.0, 0.0, 0.2, 0.2))]
    later = [_detection("p", "face", 1000, 2000, (0.0, 0.0, 0.2, 0.2))]
    assert eval_detections.match_detections(truth, other_type) == []
    assert eval_detections.match_detections(truth, later) == []


def test_audio_uses_temporal_iou() -> None:
    truth = [_detection("t", "speech_pii", 0, 1000, None)]
    short = [_detection("p", "speech_pii", 0, 100, None)]
    longer = [_detection("p", "speech_pii", 0, 600, None)]
    assert eval_detections.temporal_iou(0, 100, 0, 1000) == pytest.approx(0.1)
    assert eval_detections.match_detections(truth, short) == []
    assert eval_detections.match_detections(truth, longer) == [(0, 0)]


def test_point_in_time_inside_span_matches_audio() -> None:
    truth = [_detection("t", "voice", 0, 1000, None)]
    point = [_detection("p", "voice", 400, 400, None)]
    assert eval_detections.match_detections(truth, point) == [(0, 0)]


def test_bbox_only_on_one_side_does_not_match() -> None:
    truth = [_detection("t", "face", 0, 1000, (0.0, 0.0, 0.2, 0.2))]
    prediction = [_detection("p", "face", 0, 1000, None)]
    assert eval_detections.match_detections(truth, prediction) == []


def test_greedy_match_prefers_higher_iou() -> None:
    truth = [
        _detection("a", "face", 0, 1000, (0.0, 0.0, 0.5, 0.5)),
        _detection("b", "face", 0, 1000, (0.0, 0.0, 0.2, 0.2)),
    ]
    prediction = [_detection("p", "face", 0, 1000, (0.0, 0.0, 0.2, 0.2))]
    assert eval_detections.match_detections(truth, prediction) == [(1, 0)]


def test_precision_and_recall_counts() -> None:
    truth = [
        _detection("t1", "face", 0, 1000, (0.0, 0.0, 0.2, 0.2)),
        _detection("t2", "plate", 0, 1000, (0.5, 0.5, 0.2, 0.2)),
    ]
    predictions = [
        _detection("p1", "face", 0, 1000, (0.0, 0.0, 0.2, 0.2)),
        _detection("p2", "face", 0, 1000, (0.7, 0.7, 0.2, 0.2)),
    ]
    rows = {row.type: row for row in eval_detections.evaluate(truth, predictions)}
    assert rows["face"].hits == 1
    assert rows["face"].false_positives == 1
    assert rows["face"].false_negatives == 0
    assert rows["face"].precision == pytest.approx(0.5)
    assert rows["face"].recall == pytest.approx(1.0)
    assert rows["plate"].hits == 0
    assert rows["plate"].recall == pytest.approx(0.0)
    assert rows["plate"].precision == pytest.approx(1.0)
    assert rows["razem"].hits == 1
    assert rows["razem"].false_positives == 1
    assert rows["razem"].false_negatives == 1


def test_empty_inputs_score_one() -> None:
    rows = eval_detections.evaluate([], [])
    assert len(rows) == 1
    assert rows[0].type == "razem"
    assert rows[0].precision == 1.0
    assert rows[0].recall == 1.0


def test_load_wrapped_and_bare_list(tmp_path: Path) -> None:
    item = _detection("det_0001", "text", 10, 20, (0.1, 0.1, 0.2, 0.2)).to_dict()
    wrapped = tmp_path / "wrapped.json"
    wrapped.write_text(
        json.dumps({"media": "dir/klip.mp4", "detections": [item]}),
        encoding="utf-8",
    )
    bare = tmp_path / "bare.json"
    bare.write_text(json.dumps([item]), encoding="utf-8")
    loaded, media = eval_detections.load_detections(wrapped)
    assert media == "dir/klip.mp4"
    assert loaded[0].type == "text"
    loaded_bare, media_bare = eval_detections.load_detections(bare)
    assert media_bare is None
    assert loaded_bare[0].id == "det_0001"


def test_load_rejects_bad_json(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(ValidationError, match="JSON"):
        eval_detections.load_detections(path)


def test_main_writes_markdown_table(tmp_path: Path) -> None:
    item = _detection("det_0001", "face", 0, 500, (0.2, 0.2, 0.3, 0.3)).to_dict()
    truth = tmp_path / "oznaczenia.json"
    predictions = tmp_path / "wykrycia.json"
    output = tmp_path / "raport.md"
    payload = {"media": "sample_720p.mp4", "detections": [item]}
    truth.write_text(json.dumps(payload), encoding="utf-8")
    predictions.write_text(json.dumps(payload), encoding="utf-8")
    code = eval_detections.main([str(truth), str(predictions), "--output", str(output)])
    assert code == 0
    text = output.read_text(encoding="utf-8")
    assert "Plik: sample_720p.mp4" in text
    assert "| face | 1 | 1 | 1 | 0 | 0 | 1.0000 | 1.0000 |" in text
    assert "| razem | 1 | 1 | 1 | 0 | 0 | 1.0000 | 1.0000 |" in text


def test_main_prints_polish_message_for_invalid_detection(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    path = tmp_path / "zle.json"
    path.write_text(json.dumps([{"id": "x"}]), encoding="utf-8")
    output = tmp_path / "raport.md"
    code = eval_detections.main([str(path), str(path), "--output", str(output)])
    assert code == 1
    assert "Detekcja nie ma pola" in capsys.readouterr().err
    assert not output.exists()
