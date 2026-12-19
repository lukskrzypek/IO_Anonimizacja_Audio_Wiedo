"""Testy preflightu `scripts/doctor.py` (bez sieci, bez ładowania modeli)."""

from __future__ import annotations

import doctor


def test_check_python_ok_on_current_interpreter() -> None:
    (c,) = doctor.check_python()
    assert c.status == doctor.OK


def test_models_missing_gives_fix_command(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(doctor, "ROOT", tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "profiles.yaml").write_text("dev: {}\n", encoding="utf-8")
    checks = doctor.check_models("dev")
    broken = [c for c in checks if c.status == doctor.BRAK]
    assert broken
    assert all("download_models.py --profile dev" in c.fix for c in broken)


def test_models_present_ok(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(doctor, "ROOT", tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "profiles.yaml").write_text(
        "dev:\n  vision:\n    plate_model_path: models/p.onnx\n", encoding="utf-8"
    )
    models = tmp_path / "models"
    for name in (
        "face_detection_yunet_2023mar.onnx",
        "text_detection_en_ppocrv3_2023may.onnx",
        "p.onnx",
    ):
        (models / name).parent.mkdir(exist_ok=True)
        (models / name).write_bytes(b"x")
    snap = models / "models--Systran--faster-whisper-base" / "snapshots" / "abc12345"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(b"x")
    monkeypatch.setenv("ANON_AUDIO_MODEL_DIR", str(models))
    assert {c.status for c in doctor.check_models("dev")} == {doctor.OK}


def test_both_onnxruntime_is_critical(monkeypatch) -> None:
    monkeypatch.setattr(doctor, "_installed", lambda dist: True)
    checks = doctor.check_onnxruntime("dev")
    assert checks[0].status == doctor.BRAK
    assert "pip uninstall" in checks[0].fix


def test_main_exit_code_reflects_critical(monkeypatch) -> None:
    monkeypatch.setattr(
        doctor, "run_checks", lambda profile: [doctor.Check(doctor.BRAK, "x", fix="y")]
    )
    assert doctor.main(["--profile", "dev"]) == 1
    monkeypatch.setattr(doctor, "run_checks", lambda profile: [doctor.Check(doctor.OK, "x")])
    assert doctor.main(["--profile", "dev"]) == 0


def test_models_default_dir_no_warning(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(doctor, "ROOT", tmp_path)
    (tmp_path / "models").mkdir()
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "profiles.yaml").write_text("dev: {}\n", encoding="utf-8")
    monkeypatch.delenv("ANON_AUDIO_MODEL_DIR", raising=False)
    checks = doctor.check_models("dev")
    assert not [c for c in checks if c.status == doctor.UWAGA]


def test_encoding_detects_bad_files(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(doctor, "ROOT", tmp_path)
    (tmp_path / "ok.md").write_text("zażółć", encoding="utf-8")
    (tmp_path / "bom.py").write_bytes(b"\xef\xbb\xbfx=1")
    (tmp_path / "cp.md").write_bytes("mieście".encode("cp1250"))
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "x.md").write_bytes(b"\x9c")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "x.js").write_bytes(b"\x9c")
    (c,) = doctor.check_encoding()
    assert c.status == doctor.BRAK
    assert "bom.py" in c.detail and "cp.md" in c.detail
    assert "ok.md" not in c.detail and "data" not in c.detail
    assert "node_modules" not in c.detail
