"""Import publicznych zbiorów (A3.5): adaptery, podział dev/test, limit i ewaluacja per split.

Zbiory są małymi, syntetycznymi katalogami w układzie opisanym w `docs/zbior_testowy.md`
(prawdziwe zbiory są duże i leżą poza repozytorium).
"""

from __future__ import annotations

import json
import shutil
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import eval_detections
import import_public_dataset as imp
import numpy as np
import pytest

cv2 = pytest.importorskip("cv2")


def _write_image(path: Path, width: int, height: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    assert cv2.imwrite(str(path), np.zeros((height, width, 3), np.uint8))


def _args(dataset: str, root: Path, out: Path, **over: Any) -> Any:
    import argparse

    base: dict[str, Any] = {
        "dataset": dataset,
        "dataset_dir": root,
        "limit": None,
        "seed": 42,
        "test_fraction": 0.3,
        "output_dir": out,
        "min_size_px": 0,
        "include_fisheye": False,
        "test_groups": None,
        "skip_illegible": False,
    }
    base.update(over)
    return argparse.Namespace(**base)


@pytest.fixture
def out_dir() -> Iterator[Path]:
    # katalog w data/samples (poza gitem), bo skrypt nie pisze do repozytorium
    path = imp.SAMPLES_DIR / "_test_import_tmp"
    shutil.rmtree(path, ignore_errors=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


# --- PP4AV ---------------------------------------------------------------------------


def _make_pp4av(root: Path) -> None:
    groups = {
        "paris": 4,
        "zurich": 3,
        "switzerland": 2,
        "stuttgart": 3,
        "netherlands_day": 2,
        "netherlands_night": 2,
        "fisheye": 2,
    }
    for group, count in groups.items():
        for n in range(count):
            _write_image(root / "images" / group / f"f{n}.png", 200, 100)
            lines = ["0 0.5 0.5 0.2 0.4", "1 0.1 0.1 0.2 0.2"] if n else []
            ann = root / "annotations" / group / f"f{n}.txt"
            ann.parent.mkdir(parents=True, exist_ok=True)
            ann.write_text("\n".join(lines), encoding="utf-8")
    # adnotacja bez obrazu
    (root / "annotations" / "paris" / "bez_obrazu.txt").write_text("0 0.5 0.5 0.1 0.1", "utf-8")


def test_pp4av_converts_yolo_center_boxes_and_classes(tmp_path: Path) -> None:
    _make_pp4av(tmp_path)
    result = imp.import_pp4av(tmp_path, min_px=0, include_fisheye=False)
    record = next(r for r in result.records if r.id == "paris__f1")
    face, plate = record.detections
    assert (face.type, plate.type) == ("face", "plate")
    assert face.bbox == pytest.approx((0.4, 0.3, 0.2, 0.4))  # środek 0,5 ± pół szerokości
    assert plate.bbox == pytest.approx((0.0, 0.0, 0.2, 0.2))  # przycięte do kadru
    assert (face.start_ms, face.end_ms) == (0, 40)
    assert result.skipped["brak_obrazu"] == 1
    assert result.skipped["obrazy_fisheye_pominiete"] == 2
    assert all(r.group != "fisheye" for r in result.records)


def test_pp4av_empty_annotation_is_negative_image(tmp_path: Path) -> None:
    _make_pp4av(tmp_path)
    result = imp.import_pp4av(tmp_path, min_px=0, include_fisheye=False)
    assert next(r for r in result.records if r.id == "paris__f0").detections == []


def test_pp4av_fisheye_is_separate_split_when_requested(tmp_path: Path, out_dir: Path) -> None:
    _make_pp4av(tmp_path)
    index = imp.run(_args("pp4av", tmp_path, out_dir, include_fisheye=True))
    assert set(index["splits"]) == {"dev", "test", "fisheye"}
    assert index["splits"]["fisheye"]["images"] == 2


def test_pp4av_split_keeps_groups_together_and_is_deterministic(
    tmp_path: Path, out_dir: Path
) -> None:
    _make_pp4av(tmp_path)
    first = imp.run(_args("pp4av", tmp_path, out_dir))
    second = imp.run(_args("pp4av", tmp_path, out_dir))
    assert first["images"] == second["images"]
    where: dict[str, set[str]] = {}
    for item in first["images"]:
        where.setdefault(item["split_group"], set()).add(item["split"])
    assert all(len(v) == 1 for v in where.values())  # grupa w całości w jednym splicie
    assert {"dev", "test"} <= {s for v in where.values() for s in v}


def test_pp4av_forced_test_groups_and_unknown_group(tmp_path: Path, out_dir: Path) -> None:
    _make_pp4av(tmp_path)
    index = imp.run(_args("pp4av", tmp_path, out_dir, test_groups="stuttgart"))
    assert {i["group"] for i in index["images"] if i["split"] == "test"} == {"stuttgart"}
    with pytest.raises(imp.ImportError_, match="Nieznane grupy"):
        imp.run(_args("pp4av", tmp_path, out_dir, test_groups="nigdzie"))


def test_pp4av_default_split_is_the_approved_one_with_related_groups_together(
    tmp_path: Path, out_dir: Path
) -> None:
    _make_pp4av(tmp_path)
    index = imp.run(_args("pp4av", tmp_path, out_dir))
    side = {i["group"]: i["split"] for i in index["images"]}
    assert side["paris"] == side["zurich"] == side["switzerland"] == "test"
    assert side["netherlands_day"] == side["netherlands_night"] == "dev"
    assert side["stuttgart"] == "dev"
    by_group = {i["group"]: i["split_group"] for i in index["images"]}
    assert by_group["zurich"] == by_group["switzerland"] == "zurich_switzerland"
    assert by_group["netherlands_day"] == by_group["netherlands_night"] == "netherlands"


def test_split_by_group_balances_object_types() -> None:
    def record(group: str, kinds: list[str]) -> imp.ImageRecord:
        dets = [imp._detection(i + 1, k, (0.1, 0.1, 0.1, 0.1)) for i, k in enumerate(kinds)]
        return imp.ImageRecord(f"{group}_{len(kinds)}", "x", group, 10, 10, dets)

    records = [
        record("a", ["plate"] * 8),
        record("b", ["face"] * 3 + ["plate"]),
        record("c", ["face"] * 7 + ["plate"] * 2),
    ]
    split = imp.split_by_group(records, 0.3)
    assert sorted(set(split.values())) == ["dev", "test"]
    assert split["b"] == "test"  # test dostaje i twarze, i tablice


# --- WIDER FACE ----------------------------------------------------------------------


def _make_wider(root: Path) -> None:
    (root / "wider_face_split").mkdir(parents=True)
    _write_image(root / "WIDER_val" / "images" / "0--Parade" / "a.jpg", 200, 100)
    _write_image(root / "WIDER_val" / "images" / "0--Parade" / "b.jpg", 200, 100)
    _write_image(root / "WIDER_val" / "images" / "1--Hand" / "c.jpg", 400, 200)
    (root / "wider_face_split" / "wider_face_val_bbx_gt.txt").write_text(
        "0--Parade/a.jpg\n3\n"
        "20 10 40 20 0 0 0 0 0 0\n"
        "100 50 20 10 0 0 0 1 0 0\n"  # invalid=1: pomijana
        "10 10 0 5 0 0 0 0 0 0\n"  # zerowa szerokość: pomijana
        "0--Parade/b.jpg\n0\n0 0 0 0 0 0 0 0 0 0\n"  # 0 twarzy = linia zer
        "1--Hand/c.jpg\n1\n40 20 80 40 0 0 0 0 0 0\n"
        "1--Hand/brak.jpg\n1\n1 1 5 5 0 0 0 0 0 0\n",
        encoding="utf-8",
    )


def test_wider_parses_pixels_invalid_and_zero_face_block(tmp_path: Path) -> None:
    _make_wider(tmp_path)
    result = imp.import_wider_face_val(tmp_path, min_px=0)
    by_id = {r.id: r for r in result.records}
    (face,) = by_id["0--Parade__a"].detections
    assert face.bbox == pytest.approx((0.1, 0.1, 0.2, 0.2))
    assert by_id["0--Parade__b"].detections == []
    assert by_id["1--Hand__c"].detections[0].bbox == pytest.approx((0.1, 0.1, 0.2, 0.2))
    assert result.skipped["invalid"] == 1
    assert result.skipped["pusta_ramka"] == 1
    assert result.skipped["brak_obrazu"] == 1
    assert result.types == ("face",)


def test_wider_min_size_filters_small_faces(tmp_path: Path) -> None:
    _make_wider(tmp_path)
    result = imp.import_wider_face_val(tmp_path, min_px=30)
    by_id = {r.id: r for r in result.records}
    assert by_id["0--Parade__a"].detections == []  # 40x20 ma krótszy bok 20 < 30
    assert result.skipped["za_male"] >= 1


def test_wider_random_split_is_seeded(tmp_path: Path, out_dir: Path) -> None:
    _make_wider(tmp_path)
    a = imp.run(_args("wider_face_val", tmp_path, out_dir, seed=1))
    b = imp.run(_args("wider_face_val", tmp_path, out_dir, seed=1))
    assert [i["split"] for i in a["images"]] == [i["split"] for i in b["images"]]


# --- TextOCR -------------------------------------------------------------------------


def _make_textocr(root: Path, *, with_zip: bool = True) -> None:
    data = {
        "info": {},
        "imgs": {
            "img1": {"id": "img1", "width": 200, "height": 100, "set": "val"},
            "img2": {"id": "img2", "width": 100, "height": 100, "set": "val"},
        },
        "anns": {
            "img1_1": {
                "id": "img1_1",
                "image_id": "img1",
                "bbox": [20, 10, 40, 20],
                "utf8_string": "ABC",
                "points": [20, 10, 60, 10, 60, 30, 20, 30],
            },
            "img1_2": {
                "id": "img1_2",
                "image_id": "img1",
                "bbox": [100, 50, 20, 10],
                "utf8_string": ".",
                "points": [],
            },
            "img2_1": {
                "id": "img2_1",
                "image_id": "img2",
                "bbox": [0, 0, 0, 0],
                "utf8_string": "X",
                "points": [10, 20, 50, 20, 50, 40, 10, 40],
            },
        },
        "imgToAnns": {"img1": ["img1_1", "img1_2"], "img2": ["img2_1"]},
    }
    (root / "TextOCR_0.1_val.json").write_text(json.dumps(data), encoding="utf-8")
    if with_zip:
        with zipfile.ZipFile(root / "train_val_images.zip", "w") as archive:
            archive.writestr("train_images/img1.jpg", b"x")
            archive.writestr("train_images/img2.jpg", b"x")


def test_textocr_uses_bbox_falls_back_to_points_and_marks_illegible(tmp_path: Path) -> None:
    _make_textocr(tmp_path)
    result = imp.import_textocr(tmp_path, min_px=0, skip_illegible=False)
    by_id = {r.id: r for r in result.records}
    first, second = by_id["img1"].detections
    assert first.bbox == pytest.approx((0.1, 0.1, 0.2, 0.2))
    assert first.type == "text" and first.label is None  # bez treści napisu
    assert second.label == "illegible"
    (fallback,) = by_id["img2"].detections  # bbox zerowy: ramka z `points`
    assert fallback.bbox == pytest.approx((0.1, 0.2, 0.4, 0.2))
    assert by_id["img1"].image == "train_val_images.zip!train_images/img1.jpg"


def test_textocr_can_skip_illegible(tmp_path: Path) -> None:
    _make_textocr(tmp_path)
    result = imp.import_textocr(tmp_path, min_px=0, skip_illegible=True)
    assert len(next(r for r in result.records if r.id == "img1").detections) == 1
    assert result.skipped["nieczytelne_pominiete"] == 1


def test_textocr_without_zip_is_noted(tmp_path: Path) -> None:
    _make_textocr(tmp_path, with_zip=False)
    result = imp.import_textocr(tmp_path, min_px=0, skip_illegible=False)
    assert "nie sprawdzono" in result.note


# --- limit, zapis, bezpieczeństwo ----------------------------------------------------


def test_limit_keeps_both_splits_and_writes_to_separate_dir(tmp_path: Path, out_dir: Path) -> None:
    _make_wider(tmp_path)
    for n in range(20):
        _write_image(tmp_path / "WIDER_val" / "images" / "2--X" / f"{n}.jpg", 100, 100)
    lines = "".join(f"2--X/{n}.jpg\n1\n10 10 20 20 0 0 0 0 0 0\n" for n in range(20))
    gt = tmp_path / "wider_face_split" / "wider_face_val_bbx_gt.txt"
    gt.write_text(gt.read_text(encoding="utf-8") + lines, encoding="utf-8")
    index = imp.run(_args("wider_face_val", tmp_path, out_dir, limit=8))
    assert len(index["images"]) <= 9
    assert {i["split"] for i in index["images"]} == {"dev", "test"}
    assert index["limit"] == 8


def test_output_inside_repo_outside_samples_is_refused() -> None:
    with pytest.raises(imp.ImportError_, match="data/samples"):
        imp.check_output_dir(imp.ROOT / "docs" / "zly")


def test_files_written_in_documented_format_and_no_images_copied(
    tmp_path: Path, out_dir: Path
) -> None:
    _make_pp4av(tmp_path)
    imp.run(_args("pp4av", tmp_path, out_dir))
    written = {p.suffix for p in out_dir.rglob("*") if p.is_file()}
    assert written == {".json"}  # żadnych obrazów
    sample = next((out_dir / "annotations").rglob("paris__f1.json"), None) or next(
        (out_dir / "annotations").rglob("*__f1.json")
    )
    detections, media = eval_detections.load_detections(sample)  # format z zbior_testowy.md
    assert media is not None and media.endswith("f1.png")
    assert all((d.start_ms, d.end_ms, d.status) == (0, 40, "manual") for d in detections)


def test_image_size_reads_png_and_jpeg_headers(tmp_path: Path) -> None:
    _write_image(tmp_path / "a.png", 321, 123)
    _write_image(tmp_path / "b.jpg", 321, 123)
    assert imp.image_size(tmp_path / "a.png") == (321, 123)
    assert imp.image_size(tmp_path / "b.jpg") == (321, 123)


def test_cli_reports_error_in_polish_for_missing_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert imp.main(["--dataset", "pp4av", str(tmp_path / "nie_ma")]) == 1
    assert "Brak katalogu zbioru" in capsys.readouterr().err


# --- ewaluacja per split -------------------------------------------------------------


def _copy_truth_as_predictions(index_dir: Path, pred_dir: Path, *, skip: int = 0) -> int:
    n = 0
    for path in sorted((index_dir / "annotations").rglob("*.json")):
        if n >= skip:
            target = pred_dir / path.relative_to(index_dir / "annotations")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        n += 1
    return n


def test_eval_dataset_reports_dev_and_test_separately(tmp_path: Path, out_dir: Path) -> None:
    _make_pp4av(tmp_path / "ds")
    index = imp.run(_args("pp4av", tmp_path / "ds", out_dir))
    pred = tmp_path / "pred"
    _copy_truth_as_predictions(out_dir, pred)
    reports = eval_detections.evaluate_dataset(out_dir / "index.json", pred)
    assert [r.split for r in reports] == ["dev", "test"]
    for report in reports:
        total = report.rows[-1]
        assert (total.precision, total.recall) == (1.0, 1.0)
        assert total.truths == sum(report.truth_objects.values())
        assert report.images_without_predictions == 0
    assert sum(r.images for r in reports) == len(index["images"])


def test_eval_dataset_counts_missing_prediction_files_and_ignores_unannotated_types(
    tmp_path: Path, out_dir: Path
) -> None:
    _make_wider(tmp_path / "ds")
    imp.run(_args("wider_face_val", tmp_path / "ds", out_dir))
    pred = tmp_path / "pred"
    _copy_truth_as_predictions(out_dir, pred, skip=1)  # jeden obraz bez pliku wykryć
    extra = next(pred.rglob("*.json"))
    payload = json.loads(extra.read_text(encoding="utf-8"))
    if payload["detections"]:
        # typ nieoznaczany w WIDER: musi zostać pominięty w ocenie
        payload["detections"].append(
            {**payload["detections"][0], "id": "det_9999", "type": "plate"}
        )
    extra.write_text(json.dumps(payload), encoding="utf-8")
    reports = eval_detections.evaluate_dataset(out_dir / "index.json", pred)
    assert sum(r.images_without_predictions for r in reports) == 1
    assert all(row.type in {"face", "razem"} for r in reports for row in r.rows)
    assert sum(r.rows[-1].false_positives for r in reports) == 0


def test_eval_cli_writes_measurement_json_and_md(tmp_path: Path, out_dir: Path) -> None:
    _make_pp4av(tmp_path / "ds")
    imp.run(_args("pp4av", tmp_path / "ds", out_dir))
    pred = tmp_path / "pred"
    _copy_truth_as_predictions(out_dir, pred)
    measure = tmp_path / "pomiary"
    code = eval_detections.main(
        [
            "--index",
            str(out_dir / "index.json"),
            "--pred-dir",
            str(pred),
            "--machine",
            "laptop-cpu",
            "--measure-dir",
            str(measure),
        ]
    )
    assert code == 0
    record_path = next(measure.glob("*_pp4av_ewaluacja.json"))
    record = json.loads(record_path.read_text(encoding="utf-8"))
    assert set(record["wynik"]) == {"dev", "test"}
    assert record["maszyna"] == "laptop-cpu" and "commit" in record
    assert (
        next(measure.glob("*_pp4av_ewaluacja.md"))
        .read_text(encoding="utf-8")
        .startswith("# Ewaluacja zbioru")
    )


def test_eval_cli_does_not_save_measurement_for_debug_subset(tmp_path: Path, out_dir: Path) -> None:
    _make_pp4av(tmp_path / "ds")
    imp.run(_args("pp4av", tmp_path / "ds", out_dir, limit=4))
    pred = tmp_path / "pred"
    _copy_truth_as_predictions(out_dir, pred)
    measure = tmp_path / "pomiary"
    eval_detections.main(
        [
            "--index",
            str(out_dir / "index.json"),
            "--pred-dir",
            str(pred),
            "--machine",
            "laptop-cpu",
            "--measure-dir",
            str(measure),
        ]
    )
    assert not measure.exists()
