"""scripts/rtx_session.py: wznawianie, atomowość, metadane, brak CUDA (# ATRAPA)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
import rtx_preflight as pre
import rtx_session as rs

META_KEYS = {
    "data",
    "maszyna",
    "profil_zadany",
    "profil_faktyczny",
    "actual_profile",
    "kontrola_krzyzowa",
    "commit",
    "drzewo_czyste",
    "pip_freeze",
    "nvidia_smi",
    "wersje",
    "czas_s",
    "kod_wyjscia",
    "argv",
    "quick",
    "artefakty",
}

SMI_SAMPLE = """
| NVIDIA-SMI 560.94                 Driver Version: 560.94         CUDA Version: 12.6     |
|   0  NVIDIA GeForce RTX 3060 Ti     Off |                  N/A      40C    P8 |
|  10%   45C    P8               15W / 200W |    800MiB /  8192MiB |     10%      Default |
"""


def _gpu_line() -> str:
    payload = {
        "zadany": "gpu",
        "urzadzenie": "cuda",
        "ort": {"yunet.onnx": ["CUDAExecutionProvider", "CPUExecutionProvider"]},
        "ctranslate2": {"device": "cuda", "compute_type": "int8_float16", "cuda_device_count": 1},
        "wersje": {"onnxruntime": "1.32.0", "ctranslate2": "4.9.2"},
    }
    return "ACTUAL_PROFILE " + json.dumps(payload)


def _cpu_line() -> str:
    payload = {
        "zadany": "gpu",
        "urzadzenie": "cpu",
        "ort": {"yunet.onnx": ["CPUExecutionProvider"]},
        "ctranslate2": {"device": "cpu", "compute_type": "int8", "cuda_device_count": 0},
        "wersje": {"onnxruntime": "1.32.0", "ctranslate2": "4.9.2"},
    }
    return "ACTUAL_PROFILE " + json.dumps(payload)


def _stage(tmp_path: Path, script: Path, name: str = "krok") -> rs.Stage:
    return rs.Stage(
        "E1",
        "atrapa",
        [
            rs.Step(
                name,
                [sys_exe(), str(script)],
                profil_zadany="gpu",
                wymaga_profilu_gpu=True,
            )
        ],
        [],
        wymaga_cuda=False,
    )


def sys_exe() -> str:
    return rs.PYTHON


def _write_child(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8", newline="\n")


def test_write_json_atomic_keeps_previous_on_replace_error(tmp_path: Path, monkeypatch):
    target = tmp_path / "wynik.json"
    rs.write_json_atomic(target, {"status": "ok", "n": 1})
    original = target.read_text(encoding="utf-8")

    def boom(src, dst):
        raise OSError("replace failed")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        rs.write_json_atomic(target, {"status": "ok", "n": 2})
    assert target.read_text(encoding="utf-8") == original
    leftovers = list(tmp_path.glob("*.tmp"))
    assert leftovers == []


def test_resume_skips_ok_and_force_reruns(tmp_path: Path):
    child = tmp_path / "child.py"
    marker = tmp_path / "runs.txt"
    _write_child(
        child,
        "from pathlib import Path\n"
        f"p = Path(r'{marker}')\n"
        "n = int(p.read_text(encoding='utf-8')) if p.is_file() else 0\n"
        "p.write_text(str(n+1), encoding='utf-8')\n"
        f"print({_gpu_line()!r})\n",
    )
    out = tmp_path / "out"
    work = tmp_path / "work"
    samples = [{"vram_mb": 800.0, "gpu_util": 10.0}, {"vram_mb": 2000.0, "gpu_util": 80.0}]
    stages = [_stage(tmp_path, child)]
    assert (
        rs.run_session(
            stages=stages,
            out_dir=out,
            workdir=work,
            machine="rtx3060ti",
            quick=False,
            force=False,
            sampler_samples=samples,
        )
        == 0
    )
    assert marker.read_text(encoding="utf-8") == "1"
    assert (
        rs.run_session(
            stages=stages,
            out_dir=out,
            workdir=work,
            machine="rtx3060ti",
            quick=False,
            force=False,
            sampler_samples=samples,
        )
        == 0
    )
    assert marker.read_text(encoding="utf-8") == "1"
    assert (
        rs.run_session(
            stages=stages,
            out_dir=out,
            workdir=work,
            machine="rtx3060ti",
            quick=False,
            force=True,
            sampler_samples=samples,
        )
        == 0
    )
    assert marker.read_text(encoding="utf-8") == "2"


def test_failed_step_is_retried(tmp_path: Path):
    child = tmp_path / "child.py"
    flag = tmp_path / "flag.txt"
    _write_child(
        child,
        "from pathlib import Path\n"
        "import sys\n"
        f"flag = Path(r'{flag}')\n"
        "if not flag.is_file():\n"
        "    flag.write_text('1', encoding='utf-8')\n"
        "    sys.exit(1)\n"
        f"print({_gpu_line()!r})\n",
    )
    out = tmp_path / "out"
    samples = [{"vram_mb": 800.0, "gpu_util": 10.0}, {"vram_mb": 2000.0, "gpu_util": 80.0}]
    stages = [_stage(tmp_path, child)]
    assert (
        rs.run_session(
            stages=stages,
            out_dir=out,
            workdir=tmp_path / "work",
            machine="rtx3060ti",
            quick=False,
            force=False,
            sampler_samples=samples,
        )
        == 1
    )
    payload = json.loads((out / "E1" / "krok.json").read_text(encoding="utf-8"))
    assert payload["status"] == "blad"
    assert (
        rs.run_session(
            stages=stages,
            out_dir=out,
            workdir=tmp_path / "work",
            machine="rtx3060ti",
            quick=False,
            force=False,
            sampler_samples=samples,
        )
        == 0
    )
    payload = json.loads((out / "E1" / "krok.json").read_text(encoding="utf-8"))
    assert payload["status"] == "ok"


def test_metadata_keys_and_parsers(tmp_path: Path):
    child = tmp_path / "child.py"
    _write_child(child, f"print({_gpu_line()!r})\n")
    out = tmp_path / "out"
    samples = [{"vram_mb": 800.0, "gpu_util": 10.0}, {"vram_mb": 2100.0, "gpu_util": 70.0}]
    rs.run_session(
        stages=[_stage(tmp_path, child)],
        out_dir=out,
        workdir=tmp_path / "work",
        machine="rtx3060ti",
        quick=False,
        force=False,
        sampler_samples=samples,
    )
    payload = json.loads((out / "E1" / "krok.json").read_text(encoding="utf-8"))
    assert META_KEYS <= set(payload["meta"])
    assert payload["meta"]["profil_faktyczny"] == "gpu"
    freeze = out / "pip_freeze.txt"
    assert freeze.is_file()
    mtime = freeze.stat().st_mtime_ns
    rs.ensure_pip_freeze(out)
    assert freeze.stat().st_mtime_ns == mtime
    info = rs.parse_nvidia_smi(SMI_SAMPLE)
    assert info["sterownik"] == "560.94"
    assert info["cuda"] == "12.6"
    assert info["model"] and "3060" in info["model"]
    assert rs.parse_ffmpeg_version("ffmpeg version 7.1-full\nbuilt with gcc") == (
        "ffmpeg version 7.1-full"
    )


def test_git_clean_ignores_pomiary(monkeypatch, tmp_path: Path):
    def fake_run(cmd, **kwargs):
        class Done:
            returncode = 0
            stdout = ""

        done = Done()
        if cmd[:2] == ["git", "rev-parse"]:
            done.stdout = "abc1234\n"
        elif cmd[:2] == ["git", "status"]:
            done.stdout = " M docs/pomiary/rtx_session/x.json\n"
        return done

    monkeypatch.setattr(rs.subprocess, "run", fake_run)
    commit, clean = rs.git_info(tmp_path)
    assert commit == "abc1234"
    assert clean is True


def test_cpu_child_is_never_gpu(tmp_path: Path):
    child = tmp_path / "child.py"
    _write_child(child, f"print({_cpu_line()!r})\n")
    out = tmp_path / "out"
    samples = [{"vram_mb": 800.0, "gpu_util": 1.0}, {"vram_mb": 810.0, "gpu_util": 1.0}]
    code = rs.run_session(
        stages=[_stage(tmp_path, child)],
        out_dir=out,
        workdir=tmp_path / "work",
        machine="rtx3060ti",
        quick=False,
        force=False,
        sampler_samples=samples,
    )
    assert code == 1
    payload = json.loads((out / "E1" / "krok.json").read_text(encoding="utf-8"))
    assert payload["meta"]["profil_faktyczny"] in {"cpu", "nieznany"}
    assert payload["meta"]["profil_faktyczny"] != "gpu"
    assert payload["status"] == "blad"


def test_missing_actual_profile_is_unknown(tmp_path: Path):
    child = tmp_path / "child.py"
    _write_child(child, "print('brak sondy')\n")
    out = tmp_path / "out"
    samples = [{"vram_mb": 800.0, "gpu_util": 50.0}, {"vram_mb": 2000.0, "gpu_util": 50.0}]
    rs.run_session(
        stages=[_stage(tmp_path, child)],
        out_dir=out,
        workdir=tmp_path / "work",
        machine="rtx3060ti",
        quick=False,
        force=False,
        sampler_samples=samples,
    )
    payload = json.loads((out / "E1" / "krok.json").read_text(encoding="utf-8"))
    assert payload["meta"]["profil_faktyczny"] == "nieznany"
    assert payload["status"] == "blad"


def test_cross_check_mismatch_is_unknown():
    actual = json.loads(_gpu_line().split(" ", 1)[1])
    check = rs.cross_check(actual, {"vram_przyrost_mb": 1.0, "gpu_util_max": 1.0})
    assert check == "niezgodne"
    profile, warnings = rs.decide_profile("gpu", actual, check)
    assert profile == "nieznany"
    assert profile != "gpu"
    assert warnings


def test_preflight_cpu_session_fails(monkeypatch, capsys):
    # ATRAPA: ORT zwraca tylko CPUExecutionProvider
    class FakeSession:
        def __init__(self, path, providers=None):
            self._providers = ["CPUExecutionProvider"]

        def get_providers(self):
            return list(self._providers)

        def get_inputs(self):
            class Inp:
                name = "input"
                shape = [1, 3, 640, 640]

            return [Inp()]

        def run(self, *_a, **_k):
            return []

    class FakeOrt:
        InferenceSession = FakeSession

    class FakeCt2:
        @staticmethod
        def get_cuda_device_count():
            return 0

    monkeypatch.setitem(__import__("sys").modules, "onnxruntime", FakeOrt)
    monkeypatch.setitem(__import__("sys").modules, "ctranslate2", FakeCt2)

    class Settings:
        face_model_path = Path("face.onnx")
        plate_model_path = Path("plate.onnx")
        text_model_path = Path("text.onnx")

    dummy = Path(__file__)
    Settings.face_model_path = dummy
    Settings.plate_model_path = dummy
    Settings.text_model_path = dummy
    monkeypatch.setattr(
        "vision.settings.load_vision_settings", lambda name: Settings, raising=False
    )
    import vision.settings as vs

    monkeypatch.setattr(vs, "load_vision_settings", lambda name: Settings)
    code = pre.main([])
    captured = capsys.readouterr()
    text = captured.out + captured.err
    assert code != 0
    assert "napraw:" in text
    assert "onnxruntime-gpu" in text


def test_dry_run_unknown_without_history(tmp_path: Path, capsys, monkeypatch):
    called = {"n": 0}

    def boom(*_a, **_k):
        called["n"] += 1
        raise AssertionError("dry-run nie uruchamia kroków")

    monkeypatch.setattr(rs, "run_subprocess", boom)
    child = tmp_path / "child.py"
    _write_child(child, "print('x')\n")
    stages = [_stage(tmp_path, child)]
    rs.dry_run(stages, tmp_path / "out", tmp_path / "work", quick=False, force=False)
    text = capsys.readouterr().out
    assert "nieznany" in text
    assert called["n"] == 0


def test_dry_run_uses_median_history(tmp_path: Path, capsys, monkeypatch):
    hist_root = tmp_path / "docs" / "pomiary" / "rtx_session" / "2026-12-01" / "E1"
    hist_root.mkdir(parents=True)
    for i, seconds in enumerate((10.0, 20.0, 30.0)):
        folder = tmp_path / "docs" / "pomiary" / "rtx_session" / f"2026-12-0{i + 1}" / "E1"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "krok.json").write_text(
            json.dumps({"status": "ok", "meta": {"czas_s": seconds}}),
            encoding="utf-8",
        )
    monkeypatch.setattr(rs, "_ROOT", tmp_path)
    child = tmp_path / "child.py"
    _write_child(child, "print('x')\n")
    rs.dry_run([_stage(tmp_path, child)], tmp_path / "out", tmp_path / "work", False, False)
    text = capsys.readouterr().out
    assert "20 s" in text
    assert "nieznany" not in text.split("krok")[-1] or "czas 20 s" in text


def test_subprocess_utf8_polish(tmp_path: Path):
    child = tmp_path / "child.py"
    _write_child(
        child,
        "import os, sys\n"
        "sys.stdout.reconfigure(encoding='utf-8')\n"
        "print('zażółć', os.environ.get('PYTHONUTF8'))\n"
        f"print({_gpu_line()!r})\n",
    )
    log = tmp_path / "krok.log"
    outcome = rs.run_subprocess([rs.PYTHON, str(child)], log)
    assert "zażółć" in outcome.stdout
    assert "1" in outcome.stdout
    assert "zażółć" in log.read_text(encoding="utf-8")
