"""rtx_session E9 (SCRFD-10G): opt-in, wagi poza repo, SHA-256, brak środowiska (# ATRAPA)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
import rtx_session as rs

EXPECTED = "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91"


def _stages(tmp_path: Path, quick: bool = False) -> list[rs.Stage]:
    return rs.build_stages(tmp_path / "out", tmp_path / "work", "rtx3060ti", quick)


def test_e9_is_opt_in(tmp_path: Path):
    stages = _stages(tmp_path)
    assert "E9" not in [s.id for s in rs.select_stages(stages, None, None)]
    assert [s.id for s in rs.select_stages(stages, ["E9"], None)] == ["E9"]
    assert "E9" in [s.id for s in rs.select_stages(stages, ["e0", "e9"], None)]
    assert next(s for s in stages if s.id == "E9").opt_in is True


def test_default_dry_run_skips_e9_and_only_includes_it(capsys, monkeypatch):
    assert rs.main(["--dry-run"]) == 0
    assert "E9 SCRFD-10G" not in capsys.readouterr().out
    assert rs.main(["--dry-run", "--only", "E9"]) == 0
    out = capsys.readouterr().out
    assert "E9 SCRFD-10G" in out and "[wagi]" in out and "[bench]" in out
    assert rs.main(["--dry-run", "E9"]) == 0  # polecenie pozycyjne też działa
    assert "E9 SCRFD-10G" in capsys.readouterr().out


def test_expected_sha_is_read_from_decyzje():
    assert rs.scrfd_expected_sha() == EXPECTED
    assert rs.scrfd_expected_sha(Path("nie-ma-takiego-pliku.md")) is None


def test_bench_step_calls_experiment_script_with_weights(tmp_path: Path, monkeypatch):
    weights = tmp_path / "poza" / "det_10g.onnx"
    monkeypatch.setenv("SCRFD_ONNX", str(weights))
    e9 = next(s for s in _stages(tmp_path) if s.id == "E9")
    bench = e9.kroki[1]
    assert "eksperyment_detektora.py" in bench.argv[1]
    assert bench.argv[2] == "bench"
    assert bench.argv[bench.argv.index("--scrfd-weights") + 1] == str(weights)
    assert bench.argv[bench.argv.index("--variants") + 1] == "a,b,c"
    assert bench.requires == ["wagi"]
    quick = next(s for s in _stages(tmp_path, True) if s.id == "E9").kroki[1]
    assert quick.argv[quick.argv.index("--variants") + 1] == "a"


def _run_weights() -> rs.RunOutcome:
    return rs.builtin_e9_wagi(rs.Step("wagi", []), {})


def test_missing_env_gives_readable_message(monkeypatch):
    monkeypatch.delenv("SCRFD_ONNX", raising=False)
    outcome = _run_weights()
    assert outcome.returncode == 1
    assert "SCRFD_ONNX" in outcome.stdout and "POZA repo" in outcome.stdout


def test_missing_file_gives_readable_message(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SCRFD_ONNX", str(tmp_path / "brak.onnx"))
    outcome = _run_weights()
    assert outcome.returncode == 1
    assert "nie istnieje" in outcome.stdout


def test_weights_inside_repo_are_rejected(monkeypatch):
    inside = rs._ROOT / "README.md"  # istniejący plik w repo
    monkeypatch.setenv("SCRFD_ONNX", str(inside))
    outcome = _run_weights()
    assert outcome.returncode == 1
    assert "w repozytorium" in outcome.stdout


def test_wrong_sha_is_rejected(tmp_path: Path, monkeypatch):
    weights = tmp_path / "det_10g.onnx"
    weights.write_bytes(b"to nie sa wagi")
    monkeypatch.setenv("SCRFD_ONNX", str(weights))
    outcome = _run_weights()
    assert outcome.returncode == 1
    assert "SHA-256" in outcome.stdout and EXPECTED in outcome.stdout


def test_missing_cuda_environment_is_readable(tmp_path: Path, monkeypatch):
    weights = tmp_path / "det_10g.onnx"
    weights.write_bytes(b"atrapa")
    sha = hashlib.sha256(b"atrapa").hexdigest()
    monkeypatch.setenv("SCRFD_ONNX", str(weights))
    monkeypatch.setattr(rs, "scrfd_expected_sha", lambda *_a: sha)
    monkeypatch.setattr(rs, "cuda_env_problem", lambda: "onnxruntime bez CUDAExecutionProvider")
    outcome = _run_weights()
    assert outcome.returncode == 1
    assert "środowisko" in outcome.stdout and "CUDAExecutionProvider" in outcome.stdout
    assert "napraw:" not in outcome.stdout


def test_good_weights_record_sha_and_license(tmp_path: Path, monkeypatch):
    weights = tmp_path / "det_10g.onnx"
    weights.write_bytes(b"atrapa")
    sha = hashlib.sha256(b"atrapa").hexdigest()
    monkeypatch.setenv("SCRFD_ONNX", str(weights))
    monkeypatch.setattr(rs, "scrfd_expected_sha", lambda *_a: sha)
    monkeypatch.setattr(rs, "cuda_env_problem", lambda: None)
    outcome = _run_weights()
    assert outcome.returncode == 0
    info = outcome.extra["wagi"]
    assert info["sha256"] == sha and info["poza_repo"] is True
    assert "niekomercyjn" in info["licencja"]
    assert str(tmp_path) not in json.dumps(info)  # bez pełnej ścieżki użytkownika


def _e9_stage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, weights: Path | None) -> rs.Stage:
    if weights is None:
        monkeypatch.delenv("SCRFD_ONNX", raising=False)
    else:
        monkeypatch.setenv("SCRFD_ONNX", str(weights))
    e9 = next(s for s in _stages(tmp_path) if s.id == "E9")
    e9.wymaga_cuda = False  # ATRAPA: bez wymagania wcześniejszego E0
    return e9


def _session(e9: rs.Stage, tmp_path: Path, runner: Any) -> int:
    return rs.run_session(
        stages=[e9], out_dir=tmp_path / "out", workdir=tmp_path / "w", machine="m",
        quick=False, force=False, runner=runner,
    )  # fmt: skip


def test_missing_weights_stop_stage_without_running_bench(tmp_path: Path, monkeypatch, capsys):
    e9 = _e9_stage(tmp_path, monkeypatch, None)
    calls: list[list[str]] = []

    def runner(argv: list[str], log_path: Path) -> rs.RunOutcome:
        calls.append(argv)
        return rs.RunOutcome(0, "", "", 0.1, [])

    assert _session(e9, tmp_path, runner) == 1
    assert calls == []  # bench nie wystartował
    out = capsys.readouterr().out
    assert "brak wag SCRFD-10G" in out  # czytelny powód widać w konsoli
    bench = json.loads((tmp_path / "out" / "E9" / "bench.json").read_text(encoding="utf-8"))
    assert bench["status"] == "pominiety" and "wagi" in bench["powod"]
    wagi = json.loads((tmp_path / "out" / "E9" / "wagi.json").read_text(encoding="utf-8"))
    assert wagi["status"] == "blad"


def test_full_e9_run_writes_summary_and_budget(tmp_path: Path, monkeypatch):
    weights = tmp_path / "det_10g.onnx"
    weights.write_bytes(b"atrapa")
    sha = hashlib.sha256(b"atrapa").hexdigest()
    monkeypatch.setattr(rs, "scrfd_expected_sha", lambda *_a: sha)
    monkeypatch.setattr(rs, "cuda_env_problem", lambda: None)
    e9 = _e9_stage(tmp_path, monkeypatch, weights)

    def runner(argv: list[str], log_path: Path) -> rs.RunOutcome:
        raw = Path(argv[argv.index("--out-dir") + 1])
        raw.mkdir(parents=True, exist_ok=True)
        rows = [
            {"model": "yunet", "variant": "a", "resolution": "1080p", "median_ms": 20.0,
             "mean_ms": 21.0, "tiles": 0, "providers": ["CUDAExecutionProvider"],
             "vram_peak_delta_mib": 300},
            {"model": "scrfd10g", "variant": "c", "resolution": "1080p", "median_ms": 140.0,
             "mean_ms": 141.0, "tiles": 6, "providers": ["CUDAExecutionProvider"],
             "vram_peak_delta_mib": 900},
        ]  # fmt: skip
        (raw / "2026-12-21_m_detektor_koszt.json").write_text(json.dumps({"rows": rows}))
        line = "ACTUAL_PROFILE " + json.dumps(
            {"zadany": "gpu", "urzadzenie": "cuda",
             "ort": {"det_10g.onnx": ["CUDAExecutionProvider"]},
             "ctranslate2": {}}
        )  # fmt: skip
        samples = [{"vram_mb": 800.0, "gpu_util": 3.0}, {"vram_mb": 2500.0, "gpu_util": 60.0}]
        return rs.RunOutcome(0, line + "\n", "", 1.0, samples)

    assert _session(e9, tmp_path, runner) == 0
    out = tmp_path / "out" / "E9"
    wagi = json.loads((out / "wagi.json").read_text(encoding="utf-8"))
    assert wagi["wagi"]["sha256"] == sha and "niekomercyjn" in wagi["wagi"]["licencja"]
    bench = json.loads((out / "bench.json").read_text(encoding="utf-8"))
    assert bench["meta"]["profil_faktyczny"] == "gpu"
    summary = json.loads((out / "podsumowanie.json").read_text(encoding="utf-8"))
    assert summary["budzet_1080p"]["yunet_a"]["w_budzecie"] == "tak"
    assert summary["budzet_1080p"]["scrfd10g_c"]["w_budzecie"] == "nie"
    assert any("niekomercyjnych" in w for w in summary["ostrzezenia"])
