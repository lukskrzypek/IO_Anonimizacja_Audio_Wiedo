"""Testy czystych funkcji skryptów treningu tablic (skryptów nie uruchamiamy, nic nie pobieramy)."""

from __future__ import annotations

from pathlib import Path

import prepare_plates_dataset as prep
import pytest
import train_plates as train


def test_to_coco_box_converts_normalized_to_pixels() -> None:
    box = prep.to_coco_box((0.1, 0.3, 0.2, 0.4), 1000, 500)
    assert box == pytest.approx([100.0, 100.0, 200.0, 100.0])


def test_collect_boxes_filters_class_and_flags(tmp_path: Path) -> None:
    csv_path = tmp_path / "boxes.csv"
    csv_path.write_text(
        "ImageID,LabelName,XMin,XMax,YMin,YMax,IsGroupOf,IsDepiction\n"
        f"a,{prep.CLASS_MID},0.1,0.2,0.3,0.4,0,0\n"
        f"b,{prep.CLASS_MID},0.1,0.2,0.3,0.4,1,0\n"
        f"c,{prep.CLASS_MID},0.1,0.2,0.3,0.4,0,1\n"
        "d,/m/other,0.1,0.2,0.3,0.4,0,0\n",
        encoding="utf-8",
    )
    assert set(prep.collect_boxes(csv_path)) == {"a"}


def test_output_dir_inside_test_samples_is_refused() -> None:
    with pytest.raises(SystemExit):
        prep.check_output_dir(Path("data/samples/plates"))
    prep.check_output_dir(Path("datasets/plates"))


def test_train_refuses_test_samples_and_missing_data(tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        train.check_data_dir(Path("data/samples"))
    with pytest.raises(SystemExit):
        train.check_data_dir(tmp_path)


def test_train_commands_and_exp(tmp_path: Path) -> None:
    exp = tmp_path / "exp.py"
    train.write_exp(exp, tmp_path / "ds", tmp_path / "runs", 7)
    text = exp.read_text(encoding="utf-8")
    assert "self.num_classes = 1" in text and "self.max_epoch = 7" in text
    compile(text, "exp.py", "exec")
    command = train.train_command(exp, Path("yolox_s.pth"), 16, 1)
    assert "yolox.tools.train" in command and "--fp16" in command
    assert "yolox.tools.export_onnx" in train.export_command(exp, Path("c.pth"), Path("o.onnx"))
