"""rtx_session E5-E8, pomiary kafelków, WER FLEURS i pobieranie modeli (# ATRAPA)."""

from __future__ import annotations

import json
import sys
import threading
import time
import types
import wave
from pathlib import Path
from typing import Any

import download_models as dm
import eksperyment_skala as sk
import eval_wer_fleurs as ew
import measure_common as mc
import pytest
import rtx_session as rs

# --- measure_common ------------------------------------------------------------------


def test_percentile_interpolates():
    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    assert mc.percentile(values, 50) == 3.0
    assert mc.percentile(values, 95) == pytest.approx(4.8)
    assert mc.percentile([], 50) is None
    assert mc.percentile([7.0], 95) == 7.0


def test_peak_vram_without_pynvml_is_none(monkeypatch):
    monkeypatch.setitem(sys.modules, "pynvml", None)  # import zgłasza ImportError
    with mc.PeakVram() as vram:
        pass
    assert vram.peak_mb is None and vram.delta_mb is None


def test_peak_vram_tracks_maximum(monkeypatch):
    used = [100.0, 100.0, 900.0, 300.0]
    state = {"i": 0}

    class Info:
        def __init__(self, value: float) -> None:
            self.used = int(value * 1024**2)

    fake = types.SimpleNamespace(
        nvmlInit=lambda: None,
        nvmlDeviceGetHandleByIndex=lambda _i: object(),
        nvmlDeviceGetMemoryInfo=lambda _h: Info(used[min(state.setdefault("i", 0), 3)]),
    )

    def advance(_h: object) -> Info:
        value = used[min(state["i"], len(used) - 1)]
        state["i"] += 1
        return Info(value)

    fake.nvmlDeviceGetMemoryInfo = advance  # type: ignore[assignment]
    monkeypatch.setitem(sys.modules, "pynvml", fake)
    vram = mc.PeakVram(interval_s=0.001)
    with vram:
        time.sleep(0.05)
    assert vram.peak_mb == 900.0
    assert vram.start_mb == 100.0
    assert vram.delta_mb == 800.0


# --- E5: eksperyment_skala -----------------------------------------------------------


class _StubDetector:
    def __init__(self) -> None:
        self.full_flags: list[bool] = []
        self.resets = 0

    def reset_state(self) -> None:
        self.resets += 1

    def detect(self, _frame: Any, _t_ms: int, full: bool = True) -> list[Any]:
        self.full_flags.append(full)
        return []


def test_time_frames_full_every_n_and_resets():
    detector = _StubDetector()
    times = sk.time_frames({"face": detector}, [object()] * 7, 3)  # type: ignore[dict-item]
    assert len(times) == 7
    assert detector.full_flags == [True, False, False, True, False, False, True]
    assert detector.resets == 1
    assert all(t >= 0 for t in times)


def test_time_frames_n1_always_full():
    detector = _StubDetector()
    sk.time_frames({"plate": detector}, [object()] * 3, 1)  # type: ignore[dict-item]
    assert detector.full_flags == [True, True, True]


def test_summarize_times_median_and_p95():
    summary = sk.summarize_times([float(v) for v in range(1, 101)])
    assert summary["ms_mediana"] == 50.5
    assert summary["ms_p95"] == pytest.approx(95.05, abs=0.01)
    assert sk.summarize_times([])["ms_mediana"] is None


# --- E7: eval_wer_fleurs i download_models --------------------------------------------


def _write_wav(path: Path, seconds: float = 1.0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * int(16000 * seconds))


def test_eval_wer_fleurs_raw_vs_normalized(tmp_path: Path, monkeypatch):
    lang_dir = tmp_path / "fleurs" / "en_us"
    _write_wav(lang_dir / "audio" / "test" / "a.wav")
    (lang_dir / "test.tsv").write_text(
        "1\ta.wav\tHello, World!\thello world\n", encoding="utf-8", newline="\n"
    )

    class FakeModel:  # ATRAPA
        def __init__(self, *_a: Any, **_k: Any) -> None:
            pass

        def transcribe(self, _path: str, **_k: Any) -> tuple[list[Any], None]:
            seg = types.SimpleNamespace(text=" hello world ")
            return [seg], None

    monkeypatch.setitem(
        sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel)
    )
    out = tmp_path / "wynik.json"
    code = ew.main(
        [
            "--fleurs-dir", str(tmp_path / "fleurs"), "--lang", "en", "--model", "base",
            "--device", "cpu", "--out", str(out), "--model-dir", str(tmp_path),
        ]
    )  # fmt: skip
    assert code == 0
    summary = json.loads(out.read_text(encoding="utf-8"))
    assert summary["wer_surowy"] > 0  # wielkość liter i interpunkcja liczą się w WER surowym
    assert summary["wer_znormalizowany"] == 0
    assert summary["rtf"] is not None and summary["rtf"] >= 0
    assert "vram_szczyt_mb" in summary and "ladowanie_modelu_s" in summary
    jsonl = out.with_suffix(".jsonl").read_text(encoding="utf-8")
    assert "hello" not in jsonl.lower()  # transkrypcja nie jest zapisywana


def test_eval_wer_fleurs_resumes_per_item(tmp_path: Path, monkeypatch):
    lang_dir = tmp_path / "fleurs" / "pl_pl"
    for name in ("a.wav", "b.wav"):
        _write_wav(lang_dir / "audio" / "test" / name)
    (lang_dir / "test.tsv").write_text(
        "1\ta.wav\tAla ma kota\tala ma kota\n2\tb.wav\tPies\tpies\n", encoding="utf-8"
    )
    calls: list[int] = []

    class FakeModel:  # ATRAPA
        def __init__(self, *_a: Any, **_k: Any) -> None:
            pass

        def transcribe(self, audio: Any, **_k: Any) -> tuple[list[Any], None]:
            idx = len(calls)
            calls.append(len(audio))
            return [types.SimpleNamespace(text="ala ma kota" if idx == 0 else "pies")], None

    monkeypatch.setitem(
        sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel)
    )
    out = tmp_path / "pl.json"
    args = [
        "--fleurs-dir", str(tmp_path / "fleurs"), "--lang", "pl", "--device", "cpu",
        "--out", str(out), "--model-dir", str(tmp_path),
    ]  # fmt: skip
    assert ew.main(args) == 0
    assert len(calls) == 2
    assert ew.main(args) == 0
    assert len(calls) == 2  # wznowienie: nic nie liczone drugi raz


def _write_tar_wav(tar_path: Path, member_name: str, wav_path: Path) -> None:
    import tarfile

    tar_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tar_path, "w:gz") as archive:
        archive.add(wav_path, arcname=member_name)


def test_eval_wer_fleurs_layouts_and_priority(tmp_path: Path, monkeypatch, capsys):
    class FakeModel:  # ATRAPA
        def __init__(self, *_a: Any, **_k: Any) -> None:
            pass

        def transcribe(self, _path: str, **_k: Any) -> tuple[list[Any], None]:
            return [types.SimpleNamespace(text="ala ma kota")], None

    monkeypatch.setitem(
        sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel)
    )

    sample_wav = tmp_path / "src.wav"
    _write_wav(sample_wav)
    wav_bytes = sample_wav.read_bytes()

    class FakeTable:
        def to_pylist(self) -> list[dict[str, Any]]:
            return [
                {
                    "id": 7,
                    "raw_transcription": "Ala ma kota.",
                    "transcription": "ala ma kota",
                    "audio": {"bytes": wav_bytes, "path": "p.wav"},
                }
            ]

    fake_pq = types.SimpleNamespace(read_table=lambda _p: FakeTable())
    fake_pa = types.SimpleNamespace(parquet=fake_pq)
    monkeypatch.setitem(sys.modules, "pyarrow", fake_pa)
    monkeypatch.setitem(sys.modules, "pyarrow.parquet", fake_pq)

    # 1) układ HF: data/<lang>/test.tsv + data/<lang>/audio/test.tar.gz
    d_tar = tmp_path / "hf_tar"
    tsv = d_tar / "data" / "pl_pl" / "test.tsv"
    tsv.parent.mkdir(parents=True, exist_ok=True)
    tsv.write_text("1\ta.wav\tAla ma kota.\tala ma kota\n", encoding="utf-8")
    _write_tar_wav(d_tar / "data" / "pl_pl" / "audio" / "test.tar.gz", "test/a.wav", sample_wav)
    out_tar = tmp_path / "out_tar.json"
    assert (
        ew.main(
            [
                "--fleurs-dir", str(d_tar), "--lang", "pl", "--device", "cpu",
                "--out", str(out_tar), "--model-dir", str(tmp_path),
            ]
        )
        == 0
    )  # fmt: skip
    assert "użyto formatu tsv+tar.gz" in capsys.readouterr().out
    assert json.loads(out_tar.read_text(encoding="utf-8"))["format"] == "tsv+tar.gz"

    # 2) układ parquet: parquet-data/<lang>/test-*.parquet
    d_pq = tmp_path / "hf_pq"
    pq_file = d_pq / "parquet-data" / "pl_pl" / "test-00000-of-00001.parquet"
    pq_file.parent.mkdir(parents=True, exist_ok=True)
    pq_file.write_bytes(b"atrapa")
    out_pq = tmp_path / "out_pq.json"
    assert (
        ew.main(
            [
                "--fleurs-dir", str(d_pq), "--lang", "pl", "--device", "cpu",
                "--out", str(out_pq), "--model-dir", str(tmp_path),
            ]
        )
        == 0
    )  # fmt: skip
    assert "użyto formatu parquet" in capsys.readouterr().out
    assert json.loads(out_pq.read_text(encoding="utf-8"))["format"] == "parquet"

    # 3) priorytet: gdy obecne oba (tsv+tar.gz i parquet), wybiera tsv+tar.gz
    pq_both = d_tar / "parquet-data" / "pl_pl" / "test-00000-of-00001.parquet"
    pq_both.parent.mkdir(parents=True, exist_ok=True)
    pq_both.write_bytes(b"atrapa")
    out_both = tmp_path / "out_both.json"
    assert (
        ew.main(
            [
                "--fleurs-dir", str(d_tar), "--lang", "pl", "--device", "cpu",
                "--out", str(out_both), "--model-dir", str(tmp_path),
            ]
        )
        == 0
    )  # fmt: skip
    assert "użyto formatu tsv+tar.gz" in capsys.readouterr().out

    # 4) brak żadnego układu: komunikat wymienia wszystkie sprawdzone ścieżki
    d_empty = tmp_path / "empty_fleurs"
    with pytest.raises(SystemExit) as exc:
        ew.detect_fleurs_source(d_empty, "pl_pl")
    msg = str(exc.value)
    for candidate in ew.fleurs_candidates(d_empty, "pl_pl"):
        assert str(candidate) in msg


def test_read_wav_16k_supports_ieee_float32(tmp_path: Path):
    import struct

    import numpy as np

    samples = np.zeros(16000, dtype="<f4")
    data = samples.tobytes()
    fmt_chunk = struct.pack("<HHIIHH", 3, 1, 16000, 64000, 4, 32)
    body = b"WAVEfmt " + struct.pack("<I", len(fmt_chunk)) + fmt_chunk
    body += b"data" + struct.pack("<I", len(data)) + data
    wav = tmp_path / "fleurs_float32.wav"
    wav.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)
    audio, duration = ew._read_wav_16k(wav)
    assert isinstance(audio, np.ndarray)
    assert audio.shape == (16000,)
    assert duration == pytest.approx(1.0)


def test_download_models_covers_whisper_sizes_with_pinned_hashes():
    hashes = dm.load_hashes()
    for size in ("base", "small", "medium", "large-v3"):
        repo, revision = dm.WHISPER_REPOS[size]
        assert repo == f"Systran/faster-whisper-{size}"
        assert len(revision) == 40
        for name in dm.whisper_files(size):
            assert f"faster-whisper-{size}/{name}" in hashes, (size, name)
    assert "vocabulary.json" in dm.whisper_files("large-v3")
    assert "vocabulary.txt" in dm.whisper_files("medium")


def test_download_models_rejects_unknown_extra(capsys):
    assert dm.main(["--profile", "gpu", "--whisper-extra", "nieistniejacy"]) == 1
    assert "nieobsługiwane" in capsys.readouterr().err


def test_download_models_extra_skips_profile_size(tmp_path: Path, monkeypatch):
    seen: list[str] = []

    def fake_whisper(_dir: Path, size: str, _hashes: dict[str, str]) -> dm.Result:
        seen.append(size)
        return dm.Result(f"Whisper {size}", "ok (już było)", tmp_path)

    ok = dm.Result("x", "ok (już było)", tmp_path)
    monkeypatch.setattr(dm, "download_whisper", fake_whisper)
    monkeypatch.setattr(dm, "download_yunet", lambda *_a: ok)
    monkeypatch.setattr(dm, "download_textdet", lambda *_a: ok)
    monkeypatch.setattr(dm, "download_plates", lambda *_a: ok)
    dm.run("gpu", tmp_path, extra_whisper=("small", "medium", "large-v3"))
    assert seen == ["small", "medium", "large-v3"]  # small raz (z profilu)


# --- budowa etapów --------------------------------------------------------------------


def _stages(tmp_path: Path, quick: bool) -> dict[str, rs.Stage]:
    built = rs.build_stages(tmp_path / "out", tmp_path / "work", "rtx3060ti", quick)
    return {s.id: s for s in built}


def _arg(step: rs.Step, flag: str) -> str:
    return step.argv[step.argv.index(flag) + 1]


def test_e5_bench_covers_baseline_profile_n_and_heights(tmp_path: Path):
    bench = next(s for s in _stages(tmp_path, False)["E5"].kroki if s.name == "bench_n")
    assert _arg(bench, "--bench-configs") == "baseline,profil"
    assert _arg(bench, "--tiles-n") == "1,3,5,10"
    assert _arg(bench, "--heights") == "720,1080,2160"


def test_e6_runs_cover_datasets_tiles_and_low_threshold(tmp_path: Path):
    e6 = _stages(tmp_path, False)["E6"]
    runs = [s for s in e6.kroki if s.name in rs.E6_RUNS]
    assert [s.name for s in runs] == list(rs.E6_RUNS)
    for step in runs:
        assert _arg(step, "--min-conf") == "0.05"
        assert _arg(step, "--split") == "all"  # dev i test w jednym JSONL (próg dobierany na dev)
        assert _arg(step, "--tiles") in {"off", "profile"}
        assert "--limit" not in step.argv
    assert _arg(runs[0], "--detectors") == "face,plate"
    protocols = [s for s in e6.kroki if s.name.endswith("_protocol")]
    sweeps = [s for s in e6.kroki if s.name.endswith("_progi")]
    assert len(protocols) == len(sweeps) == 6
    for step in protocols:
        assert "--protocol" in step.argv
        assert _arg(step, "--coverage-min") == "0.5"
        assert _arg(step, "--tag") == step.name.removesuffix("_protocol")
    assert _arg(next(s for s in protocols if "wider" in s.name), "--min-height-px") == "24,32,48"
    for step in sweeps:
        assert _arg(step, "--thresholds") == rs.THRESHOLDS
        assert _arg(step, "--tag") == step.name.removesuffix("_progi")
    assert rs.THRESHOLDS.split(",")[0] == "0.05" and rs.THRESHOLDS.split(",")[-1] == "0.8"


def test_e7_models_languages_and_download_step(tmp_path: Path):
    e7 = _stages(tmp_path, False)["E7"]
    assert e7.kroki[0].name == "modele"
    assert "--whisper-extra" in e7.kroki[0].argv
    names = [s.name for s in e7.kroki[1:]]
    assert names == [f"{lang}_{m}" for lang in ("pl", "en") for m in rs.E7_MODELS]
    for step in e7.kroki[1:]:
        assert _arg(step, "--compute-type") == "int8_float16"
    assert rs.E7_MODELS == ("base", "small", "medium", "large-v3")


def test_e8_outputs_outside_repo_and_30min_audio(tmp_path: Path):
    e8 = _stages(tmp_path, False)["E8"]
    assert [s.name for s in e8.kroki] == ["video2", "video1", "restore", "audio_30min"]
    for step in e8.kroki[:2]:
        out = Path(_arg(step, "--output-dir")).resolve()
        assert rs._ROOT.resolve() not in out.parents and out != rs._ROOT.resolve()
        assert _arg(step, "--profile") == "gpu"
    assert _arg(e8.kroki[3], "--loop-minutes") == "30"
    assert "video2.mp4" in _arg(e8.kroki[2], "--input")


def test_quick_e5_e8_are_reduced_and_do_not_overwrite_full(tmp_path: Path):
    stages = _stages(tmp_path, True)
    assert [s.name for s in rs.steps_for_run(stages["E7"], True)] == ["pl_base", "en_base"]
    assert [s.name for s in rs.steps_for_run(stages["E8"], True)] == ["video2", "audio_1min"]
    for step in rs.steps_for_run(stages["E6"], True):
        assert "quick" in " ".join(step.argv)
    assert "--limit" in next(s for s in stages["E6"].kroki if s.name == "pp4av_off").argv


# --- hooki zbiorcze ---------------------------------------------------------------------


def test_hook_e5_overhead_ratio(tmp_path: Path):
    rows = [
        {"konfiguracja": "baseline", "wysokosc": 720, "n": 1, "ms_mediana": 10.0, "ms_p95": 12.0,
         "vram_szczyt_mb": 2000.0},
        {"konfiguracja": "profil", "wysokosc": 720, "n": 1, "ms_mediana": 25.0, "ms_p95": 30.0,
         "vram_szczyt_mb": None},
    ]  # fmt: skip
    rs.write_json_atomic(tmp_path / "E5" / "kafelki_n.json", {"wynik": rows})
    summary = rs.hook_e5(tmp_path, False)
    assert summary is not None
    assert summary.data["narzut_kafelkow"] == [{"wysokosc": 720, "n": 1, "profil_do_baseline": 2.5}]
    assert any("VRAM" in w for w in summary.warnings)


def _protocol(scopes: dict[str, Any]) -> dict[str, Any]:
    return {"wynik": scopes}


def _cell(k: int, n: int) -> dict[str, Any]:
    return {"k": k, "n": n, "wartosc": k / n if n else None}


def test_hook_e6_table_per_dataset_type_and_config(tmp_path: Path):
    root = tmp_path / "E6"
    root.mkdir()
    for tiles, recall in (("off", 5), ("profile", 8)):
        body = {
            "dev": {
                "obrazy": 10,
                "typy": {
                    "face": {
                        "wszystkie": {
                            "recall_iou": _cell(recall, 10),
                            "precision_iou": _cell(9, 10),
                            "recall_pokrycie": _cell(recall + 1, 10),
                        }
                    }
                },
            }
        }
        (root / f"2026-12-21_rtx3060ti_pp4av_protokol_pp4av_{tiles}.json").write_text(
            json.dumps(_protocol(body)), encoding="utf-8"
        )
        (root / f"pp4av_{tiles}.jsonl").write_text(
            '{"_meta": {}}\n{"id": "1"}\n{"id": "2"}\n', encoding="utf-8"
        )
    (root / "2026-12-21_rtx3060ti_pp4av_progi_pp4av_off.json").write_text(
        json.dumps({"progi_wybrane_na_dev": {"face": 0.3}}), encoding="utf-8"
    )
    summary = rs.hook_e6(tmp_path, False)
    assert summary is not None
    assert summary.data["postep_obrazow"]["pp4av_off"] == 2  # bez wiersza _meta
    rows = summary.data["wiersze"]
    assert {(r["zbior"], r["typ"], r["kafelki"]) for r in rows} == {
        ("pp4av", "face", "off"),
        ("pp4av", "face", "profile"),
    }
    table = (root / "tabela.md").read_text(encoding="utf-8")
    assert "| pp4av | dev | face | profile | wszystkie | 80.0% (8/10)" in table
    assert summary.data["progi_wybrane_na_dev"]["pp4av_off"] == {"face": 0.3}
    # zbiory bez JSONL nie generują ostrzeżeń o braku protokołu
    assert not any("wider" in w for w in summary.warnings)


def test_hook_e6_warns_when_protocol_missing(tmp_path: Path):
    root = tmp_path / "E6"
    root.mkdir()
    (root / "textocr_off.jsonl").write_text('{"_meta": {}}\n{"id": "1"}\n', encoding="utf-8")
    summary = rs.hook_e6(tmp_path, False)
    assert summary is not None
    assert any("textocr_off" in w for w in summary.warnings)


def test_hook_e7_table_and_wer_target(tmp_path: Path):
    root = tmp_path / "E7"
    rs.write_json_atomic(
        root / "pl_small.json",
        {"n": 10, "wer_surowy": 0.2, "wer_znormalizowany": 0.12, "rtf": 0.05,
         "vram_szczyt_mb": 1500.0, "compute_type": "int8_float16"},
    )  # fmt: skip
    rs.write_json_atomic(
        root / "en_large-v3.json",
        {"n": 10, "wer_surowy": 0.1, "wer_znormalizowany": 0.05, "rtf": 0.2,
         "vram_szczyt_mb": 4000.0, "compute_type": "int8_float16"},
    )  # fmt: skip
    summary = rs.hook_e7(tmp_path, False)
    assert summary is not None
    assert len(summary.data["wiersze"]) == 2
    assert any("pl small" in w and "> cel" in w for w in summary.warnings)
    assert not any("large-v3" in w for w in summary.warnings)
    assert any("RTF 0.050" in line and "VRAM 1500 MB" in line for line in summary.lines)


def test_warning_type_and_counts():
    assert rs.warning_type("plates_inactive: detektor tablic jest atrapą") == "plates_inactive"
    assert rs.warning_type("audio_stub") == "audio_stub"
    assert rs.warning_type("") == "pusty"
    counts = rs.count_warnings(["audio_stub", "plates_inactive: x", "audio_stub (2)"])
    assert counts == {"liczba": 3, "typy": {"audio_stub": 2, "plates_inactive": 1}}
    assert rs.count_warnings(None) == {"liczba": 0, "typy": {}}


def test_hook_e8_collects_times_detections_and_warnings(tmp_path: Path):
    raw = tmp_path / "E8" / "raw"
    wynik = {
        "etapy_s": {"detect": 10.0, "audio": 5.0},
        "razem_s": 15.0,
        "wspolczynnik_do_czasu_rzeczywistego": 0.11,
        "detekcje": {"face": 3},
        "warnings": ["plates_inactive: x", "audio_stub"],
    }
    rs.write_json_atomic(raw / "2026-12-21_rtx3060ti_video2.json", {"wynik": wynik})
    rs.write_json_atomic(
        raw / "2026-12-21_rtx3060ti_odzyskiwanie.json",
        {"wynik": {"odzyskiwanie_s": 4.2, "ostrzezenia": ["audio_stub"]}},
    )
    rs.write_json_atomic(
        raw / "audio_30min.json",
        {"runs": [{"audio_s": 1800.0, "total_s": 90.0, "asr_s": 80.0, "rtf": 0.05}]},
    )
    summary = rs.hook_e8(tmp_path, False)
    assert summary is not None
    assert summary.data["warnings_lacznie"] == {
        "liczba": 3,
        "typy": {"audio_stub": 2, "plates_inactive": 1},
    }
    assert summary.data["wpisy"]["video2"]["etapy_s"] == {"detect": 10.0, "audio": 5.0}
    assert summary.data["wpisy"]["restore"]["odzyskiwanie_s"] == 4.2
    assert summary.data["wpisy"]["audio"]["rtf"] == 0.05


def test_hook_e8_none_without_results(tmp_path: Path):
    assert rs.hook_e8(tmp_path, False) is None


# --- zapis zaraz po kroku, log na bieżąco -----------------------------------------------


def test_stage_summary_written_right_after_each_step(tmp_path: Path):
    out = tmp_path / "out"
    e7 = _stages(tmp_path, False)["E7"]
    e7.wymaga_cuda = False
    e7.kroki = [s for s in e7.kroki if s.name in {"pl_small", "en_small"}]
    summary_path = out / "E7" / "podsumowanie.json"
    seen: list[bool] = []

    def runner(argv: list[str], log_path: Path) -> rs.RunOutcome:
        seen.append(summary_path.is_file())  # przed drugim krokiem podsumowanie już istnieje
        dest = Path(argv[argv.index("--out") + 1])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps({"n": 1, "wer_surowy": 0.1, "wer_znormalizowany": 0.05}))
        line = "ACTUAL_PROFILE " + json.dumps(
            {"zadany": "gpu", "urzadzenie": "cuda", "ort": {}, "ctranslate2": {"device": "cuda"}}
        )
        samples = [{"vram_mb": 800.0, "gpu_util": 5.0}, {"vram_mb": 2000.0, "gpu_util": 50.0}]
        return rs.RunOutcome(0, line + "\n", "", 1.0, samples)

    code = rs.run_session(
        stages=[e7], out_dir=out, workdir=tmp_path / "w", machine="m", quick=False,
        force=False, runner=runner,
    )  # fmt: skip
    assert code == 0
    assert seen == [False, True]
    data = json.loads(summary_path.read_text(encoding="utf-8"))
    assert len(data["wiersze"]) == 2


def test_subprocess_log_grows_during_run(tmp_path: Path):
    marker = tmp_path / "go.txt"
    child = tmp_path / "child.py"
    child.write_text(
        "import sys, time\nfrom pathlib import Path\n"
        "print('postep 1', flush=True)\n"
        f"m = Path(r'{marker}')\n"
        "for _ in range(200):\n"
        "    if m.exists():\n        break\n    time.sleep(0.05)\n"
        "print('koniec', flush=True)\n",
        encoding="utf-8",
    )
    log = tmp_path / "krok.log"
    result: list[rs.RunOutcome] = []
    thread = threading.Thread(
        target=lambda: result.append(rs.run_subprocess([sys.executable, str(child)], log))
    )
    thread.start()
    deadline = time.time() + 20
    seen_mid_run = False
    while time.time() < deadline:
        if log.is_file() and "postep 1" in log.read_text(encoding="utf-8", errors="replace"):
            seen_mid_run = thread.is_alive()
            break
        time.sleep(0.05)
    marker.write_text("x")
    thread.join(timeout=30)
    assert seen_mid_run  # postęp widoczny w logu przed końcem procesu
    assert "koniec" in log.read_text(encoding="utf-8")
    assert result and result[0].returncode == 0
