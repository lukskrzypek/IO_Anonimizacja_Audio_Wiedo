"""Tryb wsadowy `run_detectors.py` i strojenie progu w `eval_detections.py` (A3.5).

Indeks jest małym, syntetycznym zbiorem (obrazy z jasnymi prostokątami). Detektor to atrapa
oznaczona `# ATRAPA`: znajduje jasne prostokąty (pewność 0,9) i dokłada jedno słabe fałszywe
wykrycie (pewność 0,07), żeby było widać wpływ progu. Nie sprawdza jakości prawdziwych modeli.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import eval_detections as ev
import numpy as np
import pytest
import run_detectors as rd

from core.types import Detection

cv2 = pytest.importorskip("cv2")

W, H = 200, 100


class _FakeDetector:  # ATRAPA: nie jest modelem, tylko szukaczem jasnych prostokątów
    def __init__(self) -> None:
        self.calls = 0
        self.is_stub = False

    def detect(self, frame: np.ndarray, t_ms: int = 0) -> list[Detection]:
        self.calls += 1
        mask = frame[:, :, 0] > 200
        found: list[Detection] = []
        if mask.any():
            ys, xs = np.nonzero(mask)
            h, w = frame.shape[:2]
            x1, x2, y1, y2 = xs.min(), xs.max() + 1, ys.min(), ys.max() + 1
            found.append(self._det(0, (x1 / w, y1 / h, (x2 - x1) / w, (y2 - y1) / h), 0.9))
        found.append(self._det(1, (0.9, 0.9, 0.05, 0.05), 0.07))  # słabe fałszywe wykrycie
        return found

    @staticmethod
    def _det(n: int, bbox: tuple[float, float, float, float], conf: float) -> Detection:
        return Detection(f"d{n}", "face", 0, 40, bbox, None, conf, None, "auto")


def _make_dataset(root: Path) -> Path:
    """12 obrazów: grupy a/b (dev) i c (test); jeden obraz bez obiektu."""
    layout = {"a": ("dev", 4), "b": ("dev", 2), "c": ("test", 6)}
    images: list[dict[str, Any]] = []
    for group, (split, count) in layout.items():
        for n in range(count):
            image_id = f"{group}__{n:02d}"
            img = np.zeros((H, W, 3), np.uint8)
            truth: list[dict[str, Any]] = []
            if not (group == "c" and n == 0):  # obraz negatywny
                x, y, w, h = 20 + n * 10, 20, 40, 30
                img[y : y + h, x : x + w] = 255
                truth.append(
                    {
                        "id": "det_0001",
                        "type": "face",
                        "start_ms": 0,
                        "end_ms": 40,
                        "bbox": [x / W, y / H, w / W, h / H],
                        "track_id": None,
                        "confidence": 1.0,
                        "label": None,
                        "status": "manual",
                    }
                )
            rel = f"images/{group}/{n:02d}.png"
            (root / "images" / group).mkdir(parents=True, exist_ok=True)
            assert cv2.imwrite(str(root / rel), img)
            ann = root / "conv" / "annotations" / split / f"{image_id}.json"
            ann.parent.mkdir(parents=True, exist_ok=True)
            ann.write_text(json.dumps({"media": rel, "detections": truth}), encoding="utf-8")
            images.append(
                {
                    "id": image_id,
                    "split": split,
                    "group": group,
                    "split_group": group,
                    "image": rel,
                    "width": W,
                    "height": H,
                    "objects": {"face": len(truth)},
                }
            )
    index = {
        "dataset": "pp4av",
        "format": 1,
        "dataset_dir": str(root),
        "types": ["face"],
        "seed": 42,
        "limit": None,
        "images": images,
    }
    path = root / "conv" / "index.json"
    path.write_text(json.dumps(index), encoding="utf-8")
    return path


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> _FakeDetector:
    detector = _FakeDetector()
    monkeypatch.setattr(rd, "build_batch_detectors", lambda *a, **k: {"face": detector})
    return detector


def _run(index: Path, out: Path, *extra: str) -> int:
    return rd.main(["--index", str(index), "--output", str(out), "--progress-every", "0", *extra])


def _rows(path: Path) -> list[dict[str, Any]]:
    return list(rd.iter_results(path))


def test_batch_writes_meta_and_one_row_per_image(tmp_path: Path, fake: _FakeDetector) -> None:
    index, out = _make_dataset(tmp_path), tmp_path / "out.jsonl"
    assert _run(index, out) == 0
    first = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert first["_meta"]["min_conf"] == rd.DEFAULT_MIN_CONF == 0.05
    rows = _rows(out)
    assert len(rows) == 12 and len({r["id"] for r in rows}) == 12
    row = next(r for r in rows if r["id"] == "a__01")
    assert set(row) >= {"id", "split", "ms", "ms_by", "detections"}
    assert {d["confidence"] for d in row["detections"]} == {0.9, 0.07}  # niski próg zachowany
    assert fake.calls == 12  # modele (atrapa) użyte po razie na obraz


def test_split_filter(tmp_path: Path, fake: _FakeDetector) -> None:
    index, out = _make_dataset(tmp_path), tmp_path / "out.jsonl"
    assert _run(index, out, "--split", "test") == 0
    assert {r["split"] for r in _rows(out)} == {"test"} and len(_rows(out)) == 6


def test_limit_is_proportional_deterministic_and_keeps_both_splits(
    tmp_path: Path, fake: _FakeDetector
) -> None:
    index = _make_dataset(tmp_path)
    ids = []
    for name in ("x.jsonl", "y.jsonl"):
        assert _run(index, tmp_path / name, "--limit", "6") == 0
        ids.append(sorted(r["id"] for r in _rows(tmp_path / name)))
    assert ids[0] == ids[1]
    assert {r["split"] for r in _rows(tmp_path / "x.jsonl")} == {"dev", "test"}
    assert len(ids[0]) <= 7


def test_resume_skips_finished_images_and_does_not_duplicate(
    tmp_path: Path, fake: _FakeDetector
) -> None:
    index, out = _make_dataset(tmp_path), tmp_path / "out.jsonl"
    assert _run(index, out, "--split", "dev") == 0
    assert fake.calls == 6
    assert _run(index, out, "--split", "all") == 0
    assert fake.calls == 12  # tylko 6 nowych obrazów (test)
    ids = [r["id"] for r in _rows(out)]
    assert len(ids) == len(set(ids)) == 12
    assert _run(index, out) == 0 and fake.calls == 12  # nic do zrobienia


def test_resume_drops_truncated_last_line(tmp_path: Path, fake: _FakeDetector) -> None:
    index, out = _make_dataset(tmp_path), tmp_path / "out.jsonl"
    assert _run(index, out, "--split", "dev") == 0
    with out.open("a", encoding="utf-8") as handle:
        handle.write('{"id": "c__01", "split": "te')  # przerwany zapis
    assert _run(index, out) == 0
    rows = _rows(out)
    assert len(rows) == 12 and "c__01" in {r["id"] for r in rows}


def test_corrupt_image_is_logged_and_run_continues(
    tmp_path: Path, fake: _FakeDetector, caplog: pytest.LogCaptureFixture
) -> None:
    index, out = _make_dataset(tmp_path), tmp_path / "out.jsonl"
    (tmp_path / "images" / "a" / "01.png").write_bytes(b"to nie jest obraz")
    assert _run(index, out) == 0
    rows = {r["id"]: r for r in _rows(out)}
    assert len(rows) == 12
    assert "error" in rows["a__01"] and rows["a__01"]["detections"] == []
    assert sum("error" in r for r in rows.values()) == 1
    assert any("a__01" in r.getMessage() for r in caplog.records)
    calls = fake.calls
    assert _run(index, out) == 0 and fake.calls == calls  # błędny obraz nie jest ponawiany


def test_meta_mismatch_refuses_to_mix_results(tmp_path: Path, fake: _FakeDetector) -> None:
    index, out = _make_dataset(tmp_path), tmp_path / "out.jsonl"
    assert _run(index, out, "--split", "dev") == 0
    assert _run(index, out, "--min-conf", "0.2") == 1


def test_stub_detector_is_refused_not_silently_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rd.PlateDetector, "is_stub", property(lambda self: True))
    with pytest.raises(rd.BatchError, match="atrapą"):
        rd.build_batch_detectors(["plate"], "dev", "cpu", 0.05)


def test_zip_image_reference(tmp_path: Path) -> None:
    import zipfile

    ok, buf = cv2.imencode(".png", np.full((10, 20, 3), 7, np.uint8))
    assert ok
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as archive:
        archive.writestr("train_images/x.png", buf.tobytes())
    loader = rd.ImageLoader(tmp_path)
    image = loader.load("a.zip!train_images/x.png")
    loader.close()
    assert image is not None and image.shape[:2] == (10, 20)


@pytest.mark.skipif(
    not (rd._ROOT / "models" / "face_detection_yunet_2023mar.onnx").is_file(),
    reason="brak wag YuNet (models/)",
)
def test_low_confidence_threshold_is_applied_to_settings() -> None:
    detectors = rd.build_batch_detectors(["face"], "dev", "cpu", 0.05)
    assert detectors["face"]._settings.face_score_threshold == 0.05
    with pytest.raises(rd.BatchError):
        rd.build_batch_detectors(["face"], "dev", "cpu", 0.0)


# --- ewaluacja: strojenie progu -------------------------------------------------------


def _evaluated(tmp_path: Path, fake: _FakeDetector, *extra: str) -> tuple[Path, Path]:
    index, out = _make_dataset(tmp_path), tmp_path / "out.jsonl"
    assert _run(index, out, *extra) == 0
    return index, out


def test_threshold_sweep_trades_precision_for_recall_per_split(
    tmp_path: Path, fake: _FakeDetector
) -> None:
    index, out = _evaluated(tmp_path, fake)
    splits, chosen = ev.evaluate_sweep(index, ev.load_jsonl_results(out), (0.05, 0.5))
    assert [s.split for s in splits] == ["dev", "test"]
    dev, test = splits
    assert (dev.images, test.images) == (6, 6)
    assert dev.truth_objects == {"face": 6} and test.truth_objects == {"face": 5}
    for split in splits:
        low = next(r for r in split.table[0.05] if r.type == "face")
        high = next(r for r in split.table[0.5] if r.type == "face")
        assert low.recall == high.recall == 1.0  # wszystkie prawdziwe mają pewność 0,9
        assert low.false_positives == split.images  # słabe fałszywe wykrycie na każdym obrazie
        assert high.false_positives == 0  # słabe fałszywe wykrycia odpadają przy progu 0,5
        assert high.precision > low.precision
    assert chosen == {"face": 0.5}  # maks. F1 na dev (remis: niższy próg, ale tu 0,5 jest lepszy)


def test_sweep_groups_use_dev_threshold_and_report_counts(
    tmp_path: Path, fake: _FakeDetector
) -> None:
    index, out = _evaluated(tmp_path, fake)
    splits, chosen = ev.evaluate_sweep(index, ev.load_jsonl_results(out), (0.05, 0.5))
    dev = splits[0]
    assert {g.group: g.images for g in dev.groups} == {"a": 4, "b": 2}
    assert all(row.recall == 1.0 for g in dev.groups for row in g.rows)
    test_groups = {g.group: g for g in splits[1].groups}
    assert test_groups["c"].rows[0].truths == 5
    # za dużo podgrup: tabeli podgrup nie ma
    splits_few, _ = ev.evaluate_sweep(index, ev.load_jsonl_results(out), (0.05, 0.5), max_groups=1)
    assert splits_few[0].groups == []


def test_sweep_evaluates_only_images_present_in_results(
    tmp_path: Path, fake: _FakeDetector
) -> None:
    index, out = _evaluated(tmp_path, fake, "--split", "dev")
    splits, _ = ev.evaluate_sweep(index, ev.load_jsonl_results(out), (0.05,))
    assert [s.split for s in splits] == ["dev"]
    assert (splits[0].images, splits[0].images_in_index) == (6, 6)


def test_sweep_cli_dev_only_run_is_saved_with_only_dev(tmp_path: Path, fake: _FakeDetector) -> None:
    index, out = _evaluated(tmp_path, fake, "--split", "dev")
    measure = tmp_path / "pomiary"
    args = [
        "--index", str(index), "--pred-jsonl", str(out), "--machine", "laptop-cpu",
        "--measure-dir", str(measure),
    ]  # fmt: skip
    assert ev.main(args) == 0
    record = json.loads(next(measure.glob("*_pp4av_progi.json")).read_text(encoding="utf-8"))
    assert set(record["wynik"]) == {"dev"}


def test_sweep_measurement_records_profile_from_meta_not_from_default_flag(
    tmp_path: Path, fake: _FakeDetector
) -> None:
    index, out = _evaluated(tmp_path, fake, "--profile", "gpu")  # przebieg faktycznie na `gpu`
    measure = tmp_path / "pomiary"
    args = [
        "--index",
        str(index),
        "--pred-jsonl",
        str(out),
        "--machine",
        "rtx3060ti",
        "--measure-dir",
        str(measure),
    ]  # fmt: skip  (bez --profile: dawniej zapisywało się `dev`)
    assert ev.main(args) == 0
    record = json.loads(next(measure.glob("*_pp4av_progi.json")).read_text(encoding="utf-8"))
    assert record["profil"] == "gpu"


def test_resolve_profile_prefers_meta_and_never_invents_dev() -> None:
    assert ev.resolve_profile({"profile": "gpu"}, None) == "gpu"
    assert ev.resolve_profile({"profile": "gpu"}, "dev") == "gpu"  # niezgodność: wygrywa _meta
    assert ev.resolve_profile(None, "dev") == "dev"
    assert ev.resolve_profile(None, None) == ev.UNKNOWN_PROFILE


def test_sweep_cli_partial_split_is_not_saved(tmp_path: Path, fake: _FakeDetector) -> None:
    index, out = _evaluated(tmp_path, fake)
    lines = out.read_text(encoding="utf-8").splitlines()
    out.write_text("\n".join(lines[:-2]) + "\n", encoding="utf-8")  # brak 2 obrazów
    measure = tmp_path / "pomiary"
    args = [
        "--index", str(index), "--pred-jsonl", str(out), "--machine", "laptop-cpu",
        "--measure-dir", str(measure),
    ]  # fmt: skip
    assert ev.main(args) == 0 and not measure.exists()


def test_sweep_cli_writes_json_and_md_for_full_run(tmp_path: Path, fake: _FakeDetector) -> None:
    index, out = _evaluated(tmp_path, fake)
    measure = tmp_path / "pomiary"
    code = ev.main(
        ["--index", str(index), "--pred-jsonl", str(out), "--machine", "laptop-cpu",
         "--measure-dir", str(measure), "--thresholds", "0.05,0.5"]
    )  # fmt: skip
    assert code == 0
    record = json.loads(next(measure.glob("*_pp4av_progi.json")).read_text(encoding="utf-8"))
    assert set(record["wynik"]) == {"dev", "test"}
    assert record["progi_wybrane_na_dev"] == {"face": 0.5}
    assert set(record["wynik"]["dev"]["progi"]) == {"0.05", "0.5"}
    assert record["wynik"]["dev"]["czas_ms_na_obraz"]["face"]["mean"] >= 0
    assert (
        next(measure.glob("*_pp4av_progi.md")).read_text(encoding="utf-8").startswith("# Ewaluacja")
    )


def test_sweep_cli_does_not_save_debug_subset(tmp_path: Path, fake: _FakeDetector) -> None:
    index, out = _evaluated(tmp_path, fake, "--limit", "6")
    measure = tmp_path / "pomiary"
    code = ev.main(
        ["--index", str(index), "--pred-jsonl", str(out), "--machine", "laptop-cpu",
         "--measure-dir", str(measure)]
    )  # fmt: skip
    assert code == 0 and not measure.exists()


def test_group_threshold_override(tmp_path: Path, fake: _FakeDetector) -> None:
    index, out = _evaluated(tmp_path, fake)
    _splits, chosen = ev.evaluate_sweep(
        index, ev.load_jsonl_results(out), (0.05, 0.5), group_threshold=0.05
    )
    assert chosen == {"face": 0.05}


def test_loader_counts_bad_lines_and_errors(tmp_path: Path) -> None:
    path = tmp_path / "r.jsonl"
    path.write_text(
        '{"_meta": {"dataset": "x"}}\n'
        '{"id": "a", "split": "dev", "ms_by": {"face": 5}, "detections": []}\n'
        '{"id": "b", "split": "dev", "error": "boom", "detections": []}\n'
        "{zepsute\n",
        encoding="utf-8",
    )
    result = ev.load_jsonl_results(path)
    assert set(result.predictions) == {"a", "b"} and result.errors == {"b"}
    assert result.bad_lines == 1 and result.meta == {"dataset": "x"}
