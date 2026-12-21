"""rtx_session E1-E4 i ffmpeg_bench: alarm GPU/CPU, RTF, VRAM 8 GB, kodeki (# ATRAPA)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import ffmpeg_bench as fb
import pytest
import rtx_session as rs

SMI_LINE = "|  10%   45C    P8   15W / 200W |    800MiB /  8192MiB |     10%      Default |"


def _profile_line(device: str, ort: dict[str, list[str]] | None = None) -> str:
    payload = {
        "zadany": "gpu",
        "urzadzenie": device,
        "ort": ort or {},
        "ctranslate2": {"device": None, "compute_type": None, "cuda_device_count": 1},
        "wersje": {},
    }
    return "ACTUAL_PROFILE " + json.dumps(payload)


def _run(stage: rs.Stage, out: Path, tmp: Path, runner: Any, *, quick: bool = False) -> int:
    stage.wymaga_cuda = False  # ATRAPA: bez wymagania wcześniejszego E0
    return rs.run_session(
        stages=[stage],
        out_dir=out,
        workdir=tmp / "work",
        machine="atrapa",
        quick=quick,
        force=False,
        runner=runner,
    )


def test_parse_nvidia_smi_vram_total():
    assert rs.parse_nvidia_smi(SMI_LINE)["vram_mb"] == 8192


def test_parse_actual_profile_merges_worker_and_parent():
    worker = _profile_line("cuda", {"yunet.onnx": ["CUDAExecutionProvider"]})
    parent = _profile_line("brak")
    merged = rs.parse_actual_profile(f"{worker}\n{parent}\n")
    assert merged is not None
    assert merged["urzadzenie"] == "cuda"
    assert "yunet.onnx" in merged["ort"]


def test_parse_actual_profile_mixed_workers_not_cuda():
    cuda = _profile_line("cuda", {"a.onnx": ["CUDAExecutionProvider"]})
    cpu = _profile_line("cpu", {"b.onnx": ["CPUExecutionProvider"]})
    merged = rs.parse_actual_profile(f"{cuda}\n{cpu}\n")
    assert merged is not None
    assert merged["urzadzenie"] == "mieszane"
    profile, _ = rs.decide_profile("gpu", merged, "zgodne")
    assert profile != "gpu"


def test_decide_profile_cpu_requested():
    actual = rs.parse_actual_profile(_profile_line("cpu", {"a.onnx": ["CPUExecutionProvider"]}))
    assert rs.decide_profile("cpu", actual, "zgodne")[0] == "cpu"
    cuda = rs.parse_actual_profile(_profile_line("cuda"))
    assert rs.decide_profile("cpu", cuda, "niezgodne")[0] == "nieznany"


def test_summarize_samples_means_and_max():
    summary = rs.summarize_samples(
        [
            {"vram_mb": 800.0, "gpu_util": 10.0},
            {"vram_mb": 3000.0, "gpu_util": 50.0, "cpu": 90.0},
            {"vram_mb": 2000.0, "gpu_util": 30.0, "cpu": 70.0},
        ]
    )
    assert summary["vram_szczyt_mb"] == 3000.0
    assert summary["gpu_util_srednia"] == 30.0
    assert summary["gpu_util_max"] == 50.0
    assert summary["cpu_srednia"] == 80.0
    assert summary["cpu_max"] == 90.0


def test_cpu_meter_uses_injected_reader():
    readings = iter([(0.0, 0.0), (25.0, 100.0), (25.0, 200.0)])
    meter = rs.CpuMeter(reader=lambda: next(readings))
    assert meter.read() == pytest.approx(75.0)
    assert meter.read() == pytest.approx(100.0)


def test_cpu_meter_real_reader_in_range():
    meter = rs.CpuMeter()
    value = meter.read()
    assert value is None or 0.0 <= value <= 100.0


def _bench(rows: list[tuple[str, str, float]]) -> dict[str, Any]:
    return {
        "results": [
            {"sample": s, "metric": m, "value": v, "unit": "kl./s", "notes": ""} for s, m, v in rows
        ]
    }


def test_compare_e1_alarm_when_gpu_under_2x():
    gpu = _bench([("720p", "FPS twarze", 30.0), ("720p", "FPS tablice", 100.0)])
    cpu = _bench([("720p", "FPS twarze", 20.0), ("720p", "FPS tablice", 10.0)])
    rows = {r["model"]: r for r in rs.compare_e1(gpu, cpu)}
    assert rows["twarze"]["alarm"] is True
    assert rows["tablice"]["alarm"] is False
    assert rows["tablice"]["przyspieszenie"] == 10.0


def test_compare_e1_silent_cpu_session_is_alarm():
    gpu = _bench([("720p", "FPS tekst", 500.0)])
    gpu["results"][0]["notes"] = "CPU (UWAGA: CUDA zażądana, sesja ORT na CPUExecutionProvider)"
    cpu = _bench([("720p", "FPS tekst", 10.0)])
    assert rs.compare_e1(gpu, cpu)[0]["alarm"] is True


def test_e1_stage_writes_alarm_into_gpu_record(tmp_path: Path):
    out = tmp_path / "out"
    stages = rs.build_stages(out, tmp_path / "work", "atrapa", False)
    e1 = next(s for s in stages if s.id == "E1")
    assert [s.name for s in e1.kroki] == ["gpu", "cpu"]
    assert "--force-cpu" in e1.kroki[1].argv
    assert "--force-cpu" not in e1.kroki[0].argv

    def runner(argv: list[str], log_path: Path) -> rs.RunOutcome:
        dest = Path(argv[argv.index("--output") + 1])
        cpu = "--force-cpu" in argv
        fps = 20.0 if cpu else 30.0  # GPU tylko 1,5x szybszy: alarm
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(_bench([("720p", "FPS twarze", fps)])), encoding="utf-8")
        device = "cpu" if cpu else "cuda"
        ort = {"yunet.onnx": ["CPUExecutionProvider" if cpu else "CUDAExecutionProvider"]}
        samples = [{"vram_mb": 800.0, "gpu_util": 5.0}, {"vram_mb": 2500.0, "gpu_util": 60.0}]
        outcome = rs.RunOutcome(0, _profile_line(device, ort) + "\n", "", 1.0, samples)
        return outcome

    assert _run(e1, out, tmp_path, runner) == 0
    record = json.loads((out / "E1" / "gpu.json").read_text(encoding="utf-8"))
    assert record["alarmy"]
    assert any("ALARM E1" in w for w in record["meta"]["ostrzezenia"])
    assert record["meta"]["profil_faktyczny"] == "gpu"
    cpu_record = json.loads((out / "E1" / "cpu.json").read_text(encoding="utf-8"))
    assert cpu_record["meta"]["profil_faktyczny"] == "cpu"
    summary = json.loads((out / "E1" / "podsumowanie.json").read_text(encoding="utf-8"))
    assert summary["alarmy"]


def test_build_stages_e2_e3_e4_shape(tmp_path: Path):
    out = tmp_path / "out"
    stages = {s.id: s for s in rs.build_stages(out, tmp_path / "work", "m", False)}
    e2 = stages["E2"].kroki[0]
    assert "ffmpeg_bench.py" in e2.argv[1]
    assert e2.argv[e2.argv.index("--seconds") + 1] == "20"
    assert e2.argv[e2.argv.index("--heights") + 1 :][:3] == ["720", "1080", "2160"]
    assert {s.name for s in stages["E3"].kroki} == {
        f"{r}_{p}" for r in ("720p", "1080p", "4k") for p in ("gpu", "dev")
    }
    names = [s.name for s in stages["E4"].kroki]
    assert names == [f"{t}_{m}" for m in ("small", "medium", "large-v3") for t in ("naraz", "sekw")]
    for step in stages["E4"].kroki:
        assert "int8_float16" in step.argv


def test_quick_stages_are_reduced_and_selected(tmp_path: Path):
    out = tmp_path / "out"
    stages = {s.id: s for s in rs.build_stages(out, tmp_path / "work", "m", True)}
    assert [s.name for s in rs.steps_for_run(stages["E3"], True)] == ["720p_gpu"]
    assert [s.name for s in rs.steps_for_run(stages["E4"], True)] == ["naraz_small", "sekw_small"]
    assert len(rs.steps_for_run(stages["E1"], True)) == 2
    # artefakty quick nie nadpisują pełnych
    assert "quick" in stages["E1"].kroki[0].artifacts[0]


def _record(out: Path, stage: str, step: str, check: dict[str, Any], status: str = "ok") -> None:
    rs.write_json_atomic(
        rs.result_path(out, stage, step, False),
        {"status": status, "meta": {"kontrola_krzyzowa": {"wynik": "zgodne", **check}}},
    )


def _pipeline_raw(out: Path, tag: str, rtf: float, total: float) -> None:
    raw = out / "E3" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    payload = {
        "wynik": {
            "etapy_s": {"detekcja": total * 0.8, "audio": total * 0.2},
            "razem_s": total,
            "czas_probki_s": 20.0,
            "wspolczynnik_do_czasu_rzeczywistego": rtf,
        }
    }
    (raw / f"2026-01-01_m_pipeline_{tag}.json").write_text(json.dumps(payload), encoding="utf-8")


def test_hook_e3_rtf_estimates_and_cpu_bound(tmp_path: Path):
    out = tmp_path
    _pipeline_raw(out, "720p_gpu", 2.0, 40.0)
    _record(out, "E3", "720p_gpu", {"gpu_util_srednia": 20.0, "cpu_srednia": 90.0})
    _pipeline_raw(out, "1080p_gpu", 1.0, 20.0)
    _record(out, "E3", "1080p_gpu", {"gpu_util_srednia": 70.0, "cpu_srednia": 30.0})
    summary = rs.hook_e3(out, False)
    assert summary is not None
    rows = {r["rozdzielczosc"]: r for r in summary.data["wiersze"]}
    assert rows["720p"]["szacunek_s"] == {"138s": 276.0, "1800s": 3600.0}
    assert rows["720p"]["ograniczenie"] == "CPU"
    assert rows["1080p"]["ograniczenie"] == "GPU"
    assert any("ograniczony przez CPU" in w for w in summary.warnings)
    assert any("etapy:" in line for line in summary.lines)
    assert "CPU" in summary.data["ograniczenie_gpu"]


def test_hook_e3_none_without_data(tmp_path: Path):
    assert rs.hook_e3(tmp_path, False) is None


def test_hook_e4_fit_and_fallback(tmp_path: Path):
    _record(tmp_path, "E4", "naraz_small", {"vram_szczyt_mb": 6000.0})
    _record(tmp_path, "E4", "sekw_small", {"vram_szczyt_mb": 4000.0})
    _record(tmp_path, "E4", "naraz_large-v3", {"vram_szczyt_mb": 9000.0})
    _record(tmp_path, "E4", "sekw_large-v3", {"vram_szczyt_mb": 7000.0})
    _record(tmp_path, "E4", "naraz_medium", {"vram_szczyt_mb": None}, status="blad")
    summary = rs.hook_e4(tmp_path, False)
    assert summary is not None
    fits = {(r["model_whisper"], r["tryb"]): r["miesci_sie_8gb"] for r in summary.data["wiersze"]}
    assert fits[("small", "dwa procesy naraz")] == "tak"
    assert fits[("large-v3", "dwa procesy naraz")] == "nie"
    assert fits[("large-v3", "sekwencyjnie")] == "tak"
    assert fits[("medium", "dwa procesy naraz")] == "nieznane"
    assert any("large-v3 naraz NIE mieści" in w for w in summary.warnings)
    assert any("mieści się w 8 GB: nie" in line for line in summary.lines)


def test_hook_e4_uses_bench_report_peak(tmp_path: Path):
    _record(tmp_path, "E4", "naraz_small", {"vram_szczyt_mb": 5000.0})
    bench = tmp_path / "E4" / "raw" / "naraz_small.json"
    bench.parent.mkdir(parents=True)
    bench.write_text(
        json.dumps({"results": [{"notes": "mieści się; szczyt na karcie 8500 MB; karta X"}]}),
        encoding="utf-8",
    )
    summary = rs.hook_e4(tmp_path, False)
    assert summary is not None
    assert summary.data["wiersze"][0]["miesci_sie_8gb"] == "nie"


def test_e4_parent_without_sessions_still_gpu_with_forwarded_lines(tmp_path: Path):
    out = tmp_path / "out"
    stages = rs.build_stages(out, tmp_path / "work", "m", False)
    e4 = next(s for s in stages if s.id == "E4")
    e4.kroki = e4.kroki[:1]

    def runner(argv: list[str], log_path: Path) -> rs.RunOutcome:
        dest = Path(argv[argv.index("--output") + 1])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps({"results": []}), encoding="utf-8")
        worker = _profile_line("cuda", {"yunet.onnx": ["CUDAExecutionProvider"]})
        text = worker + "\n" + _profile_line("brak") + "\n"  # rodzic bez sesji ORT na końcu
        samples = [{"vram_mb": 800.0, "gpu_util": 2.0}, {"vram_mb": 6500.0, "gpu_util": 70.0}]
        return rs.RunOutcome(0, text, "", 1.0, samples)

    assert _run(e4, out, tmp_path, runner) == 0
    record = json.loads((out / "E4" / "naraz_small.json").read_text(encoding="utf-8"))
    assert record["meta"]["profil_faktyczny"] == "gpu"
    summary = json.loads((out / "E4" / "podsumowanie.json").read_text(encoding="utf-8"))
    assert summary["wiersze"][0]["miesci_sie_8gb"] == "tak"


def test_e4_cpu_worker_is_not_gpu(tmp_path: Path):
    out = tmp_path / "out"
    stages = rs.build_stages(out, tmp_path / "work", "m", False)
    e4 = next(s for s in stages if s.id == "E4")
    e4.kroki = e4.kroki[:1]

    def runner(argv: list[str], log_path: Path) -> rs.RunOutcome:
        cpu = _profile_line("cpu", {"yunet.onnx": ["CPUExecutionProvider"]})
        samples = [{"vram_mb": 800.0, "gpu_util": 1.0}, {"vram_mb": 810.0, "gpu_util": 1.0}]
        return rs.RunOutcome(0, cpu + "\n", "", 1.0, samples)

    assert _run(e4, out, tmp_path, runner) == 1
    record = json.loads((out / "E4" / "naraz_small.json").read_text(encoding="utf-8"))
    assert record["status"] == "blad"
    assert record["meta"]["profil_faktyczny"] != "gpu"


def test_e3_cpu_and_gpu_sampling_summary_in_record(tmp_path: Path):
    out = tmp_path / "out"
    stages = rs.build_stages(out, tmp_path / "work", "m", False)
    e3 = next(s for s in stages if s.id == "E3")
    e3.kroki = [s for s in e3.kroki if s.name == "720p_dev"]

    def runner(argv: list[str], log_path: Path) -> rs.RunOutcome:
        raw = Path(argv[argv.index("--out-dir") + 1])
        raw.mkdir(parents=True, exist_ok=True)
        payload = {
            "wynik": {
                "etapy_s": {"detekcja": 30.0},
                "razem_s": 30.0,
                "czas_probki_s": 20.0,
                "wspolczynnik_do_czasu_rzeczywistego": 1.5,
            }
        }
        (raw / "2026-01-01_m_pipeline_720p_dev.json").write_text(json.dumps(payload))
        cpu = _profile_line("cpu", {"yunet.onnx": ["CPUExecutionProvider"]})
        samples = [
            {"vram_mb": 800.0, "gpu_util": 1.0},
            {"vram_mb": 800.0, "gpu_util": 2.0, "cpu": 95.0},
        ]
        return rs.RunOutcome(0, cpu + "\n", "", 1.0, samples)

    assert _run(e3, out, tmp_path, runner) == 0
    record = json.loads((out / "E3" / "720p_dev.json").read_text(encoding="utf-8"))
    check = record["meta"]["kontrola_krzyzowa"]
    assert check["cpu_srednia"] == 95.0 and check["gpu_util_max"] == 2.0
    summary = json.loads((out / "E3" / "podsumowanie.json").read_text(encoding="utf-8"))
    assert summary["wiersze"][0]["ograniczenie"] == "CPU"


# --- ffmpeg_bench ----------------------------------------------------------------------


def test_scaling_kind():
    assert fb.scaling_kind(1080, 1080) == "brak"
    assert fb.scaling_kind(1080, 720) == "zmniejszenie"
    assert fb.scaling_kind(1080, 2160) == "powiekszenie (syntetyczne)"
    assert fb.scaling_kind(None, 2160) == "nieznane"


def test_parse_frames_takes_last_value():
    assert fb.parse_frames("frame=10\nfps=1\nframe=600\nprogress=end\n") == 600
    assert fb.parse_frames("brak") is None


def test_speedups_only_when_both_ok():
    modes = {
        "dekodowanie_cpu": {"ok": True, "czas_s": 10.0},
        "dekodowanie_cuvid": {"ok": True, "czas_s": 2.0},
        "kodowanie_libx264": {"ok": True, "czas_s": 8.0},
        "kodowanie_nvenc": {"ok": False, "czas_s": 1.0},
    }
    result = fb.speedups(modes)
    assert result["dekodowanie_gpu_vs_cpu"] == 5.0
    assert result["kodowanie_gpu_vs_cpu"] is None


def test_build_commands_use_expected_codecs(tmp_path: Path):
    commands = fb.build_commands("ffmpeg", tmp_path / "in.mp4", tmp_path / "out.mp4")
    assert "h264_cuvid" in commands["dekodowanie_cuvid"]
    assert "h264_cuvid" not in commands["dekodowanie_cpu"]
    assert "h264_nvenc" in commands["kodowanie_nvenc"]
    assert "libx264" in commands["kodowanie_libx264"]


def _fake_main_env(monkeypatch: pytest.MonkeyPatch, gpu_ok: bool, seen: list[Path]) -> None:
    monkeypatch.setattr(fb.shutil, "which", lambda _name: "ffmpeg")
    monkeypatch.setattr(fb, "probe_height", lambda _exe, _src: 1080)

    def fake_bench(exe, source, source_height, start, seconds, height, workdir):
        seen.append(workdir)
        assert workdir.is_dir()
        (workdir / "kopia.mp4").write_bytes(b"x")
        ok = {"ok": True, "czas_s": 2.0, "fps": 300.0, "klatki": 600}
        bad = {"ok": False, "blad": "brak cuvid", "czas_s": None}
        gpu = ok if gpu_ok else bad
        modes = {
            "dekodowanie_cpu": ok,
            "dekodowanie_cuvid": gpu,
            "kodowanie_libx264": ok,
            "kodowanie_nvenc": gpu,
        }
        return {
            "wysokosc": height,
            "skalowanie": fb.scaling_kind(source_height, height),
            "skalowanie_syntetyczne": height > 1080,
            "tryby": modes,
            "przyspieszenie": fb.speedups(modes),
        }

    monkeypatch.setattr(fb, "bench_height", fake_bench)


def test_ffmpeg_bench_main_records_synthetic_scaling_and_cleans(tmp_path: Path, monkeypatch):
    seen: list[Path] = []
    _fake_main_env(monkeypatch, True, seen)
    source = tmp_path / "video2.mp4"
    source.write_bytes(b"x")
    out = tmp_path / "wynik.json"
    code = fb.main(
        [
            "--input", str(source), "--heights", "1080", "2160",
            "--workdir", str(tmp_path / "work"), "--output", str(out),
        ]
    )  # fmt: skip
    assert code == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    flags = {r["wysokosc"]: r["skalowanie_syntetyczne"] for r in payload["wyniki"]}
    assert flags == {1080: False, 2160: True}
    assert "syntetyczne" in payload["uwagi"]
    assert seen and not seen[0].exists()  # katalog roboczy sprzątnięty


def test_ffmpeg_bench_main_fails_when_gpu_codec_fails(tmp_path: Path, monkeypatch):
    seen: list[Path] = []
    _fake_main_env(monkeypatch, False, seen)
    source = tmp_path / "video2.mp4"
    source.write_bytes(b"x")
    out = tmp_path / "wynik.json"
    code = fb.main(
        ["--input", str(source), "--heights", "720", "--workdir", str(tmp_path / "w"),
         "--output", str(out)]
    )  # fmt: skip
    assert code == 1
    assert json.loads(out.read_text(encoding="utf-8"))["bledy_gpu"]
    assert not seen[0].exists()


def test_ffmpeg_bench_rejects_workdir_inside_repo(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(fb.shutil, "which", lambda _name: "ffmpeg")
    source = tmp_path / "video2.mp4"
    source.write_bytes(b"x")
    code = fb.main(["--input", str(source), "--workdir", str(fb._ROOT / "reports" / "tmp_ff")])
    assert code == 1
    assert not (fb._ROOT / "reports" / "tmp_ff").exists()
