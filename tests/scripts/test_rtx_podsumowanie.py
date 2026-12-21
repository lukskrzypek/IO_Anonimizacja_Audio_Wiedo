"""rtx_podsumowanie: raport z przykładowych JSON (# ATRAPA danych, bez GPU)."""

# ruff: noqa: E501
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import rtx_podsumowanie as rp


def _w(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _record(profile: str = "gpu", status: str = "ok", requested: str = "gpu") -> dict[str, Any]:
    return {
        "status": status,
        "meta": {"profil_zadany": requested, "profil_faktyczny": profile, "kod_wyjscia": 0},
    }


def _sample(tmp_path: Path) -> Path:
    s = tmp_path / "rtx_session" / "2026-12-21"
    _w(s / "E0" / "preflight.json", _record())
    _w(
        s / "E1" / "podsumowanie.json",
        {
            "porownanie": [
                {"probka": "720p", "model": "twarze", "fps_gpu": 90, "fps_cpu": 20,
                 "przyspieszenie": 4.5, "alarm": False, "powod": ""},
                {"probka": "720p", "model": "tekst", "fps_gpu": 12, "fps_cpu": 10,
                 "przyspieszenie": 1.2, "alarm": True, "powod": "GPU 1.2x < 2x CPU"},
            ],
            "ostrzezenia": ["ALARM E1: 720p tekst: GPU 1.2x < 2x CPU"],
        },
    )  # fmt: skip
    _w(
        s / "E2" / "podsumowanie.json",
        {"wyniki": [{"wysokosc": 2160, "skalowanie_syntetyczne": True,
                     "tryby": {"dekodowanie_cuvid": {"fps": 210.0}, "dekodowanie_cpu": {"fps": 40.0},
                               "kodowanie_nvenc": {"fps": 150.0}, "kodowanie_libx264": {"fps": 25.0}},
                     "przyspieszenie": {"dekodowanie_gpu_vs_cpu": 5.25, "kodowanie_gpu_vs_cpu": 6.0}}]},
    )  # fmt: skip
    _w(
        s / "E3" / "podsumowanie.json",
        {"wiersze": [
            {"rozdzielczosc": "720p", "profil": "gpu", "rtf": 0.6, "etapy_s": {"detekcja": 8.0, "kodowanie": 2.0},
             "szacunek_s": {"138s": 82.8, "1800s": 1080.0}, "gpu_util_srednia": 55, "gpu_util_max": 90,
             "cpu_srednia": 40, "cpu_max": 70, "ograniczenie": "GPU"},
            {"rozdzielczosc": "4k", "profil": "gpu", "rtf": 1.8, "etapy_s": {"detekcja": 30.0},
             "szacunek_s": {"138s": 248.4, "1800s": 3240.0}, "gpu_util_srednia": 20, "gpu_util_max": 50,
             "cpu_srednia": 90, "cpu_max": 99, "ograniczenie": "CPU"},
        ]},
    )  # fmt: skip
    _w(
        s / "E4" / "podsumowanie.json",
        {"wiersze": [
            {"model_whisper": "small", "tryb": "dwa procesy naraz", "vram_szczyt_mb": 4000, "miesci_sie_8gb": "tak"},
            {"model_whisper": "large-v3", "tryb": "dwa procesy naraz", "vram_szczyt_mb": 9000, "miesci_sie_8gb": "nie"},
            {"model_whisper": "large-v3", "tryb": "sekwencyjnie", "vram_szczyt_mb": 7000, "miesci_sie_8gb": "tak"},
        ]},
    )  # fmt: skip
    _w(
        s / "E5" / "podsumowanie.json",
        {"wiersze": [{"konfiguracja": "baseline", "wysokosc": 1080, "n": 3, "ms_mediana": 20.0,
                      "ms_p95": 25.0, "vram_szczyt_mb": 1500}],
         "narzut_kafelkow": [{"wysokosc": 1080, "n": 3, "profil_do_baseline": 2.5}]},
    )  # fmt: skip
    cell = {"wartosc": 0.9, "k": 90, "n": 100}
    _w(
        s / "E6" / "podsumowanie.json",
        {"wiersze": [{"zbior": "pp4av", "scope": "test", "typ": "twarz", "kafelki": "profile",
                      "przekroj": "mala", "recall_iou": cell, "precision_iou": {"k": 0, "n": 0},
                      "recall_pokrycie": cell}]},
    )  # fmt: skip
    _w(
        s / "E7" / "podsumowanie.json",
        {"wiersze": [{"jezyk": "pl", "model": "small", "n": 100, "wer_surowy": 0.2,
                      "wer_znormalizowany": 0.12, "rtf": 0.05, "vram_szczyt_mb": 1800}]},
    )  # fmt: skip
    _w(s / "E8" / "podsumowanie.json", {"linie": []})
    _w(s / "E3" / "720p_dev.json", _record("cpu", requested="gpu"))
    return s


def test_wilson_known_values():
    low, high = rp.wilson(90, 100)  # type: ignore[misc]
    assert math.isclose(low, 0.8256, abs_tol=1e-3)
    assert math.isclose(high, 0.9448, abs_tol=1e-3)
    assert rp.wilson(0, 0) is None
    low0, high0 = rp.wilson(0, 10)  # type: ignore[misc]
    assert low0 == 0.0 and 0.2 < high0 < 0.35


def test_fmt_cell_shows_counts_and_interval():
    text = rp.fmt_cell({"k": 90, "n": 100})
    assert "90.0% (90/100)" in text and "82.6" in text and "94.5" in text
    assert "n=0" in rp.fmt_cell({"k": 0, "n": 0})
    assert rp.fmt_cell(None) == "n/d"


def test_rtsp_formula():
    assert rp.rtsp_latency(0.5, 4.0, 1.0) == 7.0


def test_report_sections_and_values(tmp_path: Path):
    session = rp.Session(_sample(tmp_path))
    report = rp.build_report(session, tmp_path, overhead_s=1.0)
    for heading in ("## 1.", "## 2.", "## 3.", "## 4.", "## 5.", "## 6.", "## 7.", "## 8."):
        assert heading in report
    assert "L + f·L + N" in report  # wzór opisany w pliku
    assert "| 720p | gpu | 0.60 |" in report and "detekcja (8.0 s)" in report
    # RTSP: 720p f=0.6 -> 2 s: 2+1.2+1 = 4.2 s, 4K f=1.8 niestabilne
    assert "4.2 s" in report and "niestabilne (f > 1)" in report
    assert "| small | pl | 100 | 20.0% | 12.0% | NIE |" in report
    assert "`small`: jednocześnie" in report
    assert "`large-v3`: sekwencyjnie" in report
    assert "x2.50" in report  # narzut kafelków
    assert "90.0% (90/100) [82.6–94.5]" in report
    assert "NVDEC fps" in report and "syntetyczne" in report and "210.0" in report


def test_anomalies(tmp_path: Path):
    session = rp.Session(_sample(tmp_path))
    items = rp.collect_anomalies(session)
    text = "\n".join(items)
    assert "E1 720p tekst: GPU 1.2x < 2x CPU" in text
    assert "Profil faktyczny w E3/720p_dev" in text and "cpu" in text
    assert "Brakujący etap E1" not in text and "Brakujący etap E8" not in text
    # E1 policzone raz (ostrzeżenie ALARM E1 pominięte jako duplikat)
    assert text.count("GPU 1.2x") == 1


def test_missing_stages_and_empty_session(tmp_path: Path):
    empty = tmp_path / "rtx_session" / "2026-01-01"
    empty.mkdir(parents=True)
    report = rp.build_report(rp.Session(empty), tmp_path)
    assert "Brakujący etap E3" in report and "Brakujący etap E0" in report
    assert "_Brak etapu E3._" in report


def test_main_writes_file_and_missing_session_message(tmp_path: Path, capsys):
    _sample(tmp_path)
    pomiary = tmp_path
    code = rp.main(["--sessions-dir", str(tmp_path / "rtx_session"), "--pomiary-dir", str(pomiary)])
    assert code == 0
    out = pomiary / "rtx_podsumowanie_2026-12-21.md"
    assert out.is_file() and "# Podsumowanie sesji pomiarowej RTX" in out.read_text(
        encoding="utf-8"
    )
    assert rp.main(["--sessions-dir", str(tmp_path / "nie-ma")]) == 2
    assert "Brak sesji" in capsys.readouterr().err


def test_other_json_listed(tmp_path: Path):
    _w(tmp_path / "x_pomiar.json", {"date": "2026-12-01", "rows": [1, 2, 3]})
    report = "\n".join(rp.section_other(tmp_path))
    assert "`x_pomiar.json` | 2026-12-01 | 3" in report
