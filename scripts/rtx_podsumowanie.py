"""Zbiorcze podsumowanie sesji pomiarowej RTX po polsku (Markdown).

Czyta ``docs/pomiary/rtx_session/<data>/<etap>/podsumowanie.json`` i rekordy kroków
(wyniki ``rtx_session.py``) oraz ``docs/pomiary/*.json`` i zapisuje
``docs/pomiary/rtx_podsumowanie_<data>.md``. Tylko biblioteka standardowa; niczego nie mierzy.

Użycie::

    python scripts/rtx_podsumowanie.py                  # najnowsza sesja
    python scripts/rtx_podsumowanie.py --data 2026-12-21
    python scripts/rtx_podsumowanie.py --quick           # wyniki z podkatalogu quick/
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
POMIARY = _ROOT / "docs" / "pomiary"
SESSIONS = POMIARY / "rtx_session"

STAGES = {
    "E0": "preflight",
    "E1": "GPU kontra CPU",
    "E2": "NVDEC i NVENC",
    "E3": "pipeline",
    "E4": "VRAM razem",
    "E5": "kafelki",
    "E6": "pełne ewaluacje",
    "E7": "WER FLEURS",
    "E8": "pełne nagrania",
}
RTSP_LIMIT_S = 15.0  # wymaganie: opóźnienie RTSP <= 15 s (AGENTS.md)
CHUNKS_S = (2.0, 3.0, 4.0)  # długości fragmentów strumienia do oceny
MIN_SPEEDUP = 2.0  # GPU powinno być co najmniej 2x szybsze od CPU
WER_TARGET = 0.10
VRAM_LIMIT_MB = 8192.0
WILSON_Z = 1.96  # przedział ufności 95%
RES_ORDER = ("720p", "1080p", "4k")

Json = dict[str, Any]


# ---------------------------------------------------------------- narzędzia


def load_json(path: Path) -> Json | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def sub(mapping: Any, key: str) -> Json:
    """Zagnieżdżony słownik albo pusty (odporność na brakujące pola)."""
    value = mapping.get(key) if isinstance(mapping, dict) else None
    return value if isinstance(value, dict) else {}


def num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def fmt(value: Any, digits: int = 2, unit: str = "") -> str:
    number = num(value)
    if number is None:
        return "n/d"
    return f"{number:.{digits}f}{unit}"


def wilson(k: int, n: int, z: float = WILSON_Z) -> tuple[float, float] | None:
    """Przedział Wilsona dla proporcji k/n (None, gdy n == 0)."""
    if n <= 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def fmt_cell(cell: Any) -> str:
    """Komórka metryki ``{wartosc, k, n}`` jako ``92,3% (k/n) [przedział Wilsona]``."""
    if not isinstance(cell, dict):
        return "n/d"
    k, n = cell.get("k"), cell.get("n")
    if not isinstance(k, int) or not isinstance(n, int) or n <= 0:
        return "n/d (n=0)"
    low, high = wilson(k, n)  # type: ignore[misc]
    return f"{k / n * 100:.1f}% ({k}/{n}) [{low * 100:.1f}–{high * 100:.1f}]"


def table(headers: list[str], rows: list[list[str]]) -> list[str]:
    if not rows:
        return ["_Brak danych._", ""]
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(row) + " |" for row in rows]
    return [*out, ""]


def res_key(name: Any) -> int:
    text = str(name).lower()
    return RES_ORDER.index(text) if text in RES_ORDER else len(RES_ORDER)


def find_sessions(root: Path = SESSIONS) -> list[str]:
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and p.name[:1].isdigit())


class Session:
    """Dostęp do wyników jednej sesji (``quick`` wybiera podkatalog ``quick/``)."""

    def __init__(self, directory: Path, quick: bool = False) -> None:
        self.directory = directory
        self.root = directory / "quick" if quick else directory
        self.quick = quick

    def summary(self, stage: str) -> Json | None:
        return load_json(self.root / stage / "podsumowanie.json")

    def records(self) -> list[tuple[str, str, Json]]:
        found: list[tuple[str, str, Json]] = []
        for stage in [*STAGES, "E9"]:
            folder = self.root / stage
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob("*.json")):
                if path.name == "podsumowanie.json":
                    continue
                record = load_json(path)
                if record is not None and "status" in record:
                    found.append((stage, path.stem, record))
        return found


# ---------------------------------------------------------------- sekcje


def section_rtf(session: Session) -> list[str]:
    out = ["## 1. Czynnik czasu rzeczywistego pipeline", ""]
    data = session.summary("E3")
    rows = [r for r in (data or {}).get("wiersze", []) if isinstance(r, dict)]
    if not rows:
        return [*out, "_Brak etapu E3._", ""]
    out.append(
        "Czynnik (RTF) = czas przetwarzania / czas próbki; ≤ 1 oznacza przetwarzanie szybsze niż "
        "czas rzeczywisty. Wąskie gardło: GPU-Util < 40% przy CPU > 80% to CPU, "
        "GPU-Util ≥ 40% to GPU."
    )
    out.append("")
    body: list[list[str]] = []
    for r in sorted(
        rows, key=lambda x: (str(x.get("profil")) != "gpu", res_key(x.get("rozdzielczosc")))
    ):
        stages = r.get("etapy_s")
        slowest = "n/d"
        if isinstance(stages, dict) and stages:
            numeric = {k: v for k, v in stages.items() if num(v) is not None}
            if numeric:
                key = max(numeric, key=lambda k: float(numeric[k]))
                slowest = f"{key} ({fmt(numeric[key], 1, ' s')})"
        est = sub(r, "szacunek_s")
        body.append(
            [
                str(r.get("rozdzielczosc")),
                str(r.get("profil")),
                fmt(r.get("rtf"), 2),
                fmt(est.get("138s"), 0, " s"),
                fmt(est.get("1800s"), 0, " s"),
                f"{fmt(r.get('gpu_util_srednia'), 0)}/{fmt(r.get('gpu_util_max'), 0)}%",
                f"{fmt(r.get('cpu_srednia'), 0)}/{fmt(r.get('cpu_max'), 0)}%",
                str(r.get("ograniczenie", "n/d")),
                slowest,
            ]
        )
    out += table(
        ["rozdzielczość", "profil", "RTF", "138 s →", "30 min →", "GPU-Util śr/max",
         "CPU śr/max", "wąskie gardło", "najdłuższy etap"],
        body,
    )  # fmt: skip
    return out


def rtsp_latency(rtf: float, chunk_s: float, overhead_s: float) -> float:
    """Opóźnienie fragmentu: czekanie na zebranie + przetwarzanie + stały narzut."""
    return chunk_s + rtf * chunk_s + overhead_s


def section_rtsp(session: Session, overhead_s: float) -> list[str]:
    out = ["## 2. Wykonalność RTSP", ""]
    out += [
        "Wzór: opóźnienie ≈ **L + f·L + N**, gdzie L to długość fragmentu (s), f to czynnik czasu "
        "rzeczywistego pipeline dla profilu `gpu` (sekcja 1), a N to stały narzut wejścia i "
        f"wyjścia RTSP (tu {overhead_s:g} s, parametr `--narzut-s`; nie jest mierzony w E3). "
        "Warunek stabilności kolejki: f ≤ 1, inaczej opóźnienie rośnie bez ograniczeń. "
        f"Wymaganie: opóźnienie ≤ {RTSP_LIMIT_S:g} s. Czynnik pochodzi z przetwarzania pliku, "
        "więc jest przybliżeniem dla strumienia (bez ruchu sieciowego i kodowania na żywo).",
        "",
    ]
    data = session.summary("E3")
    rows = [
        r
        for r in (data or {}).get("wiersze", [])
        if isinstance(r, dict) and r.get("profil") == "gpu" and num(r.get("rtf")) is not None
    ]
    if not rows:
        return [*out, "_Brak pomiaru E3 w profilu gpu._", ""]
    headers = ["rozdzielczość", "RTF", "f ≤ 1"] + [
        f"opóźnienie, fragment {c:g} s" for c in CHUNKS_S
    ]
    body: list[list[str]] = []
    for r in sorted(rows, key=lambda x: res_key(x.get("rozdzielczosc"))):
        rtf = float(r["rtf"])
        cells = [str(r.get("rozdzielczosc")), fmt(rtf, 2), "tak" if rtf <= 1 else "NIE"]
        for chunk in CHUNKS_S:
            if rtf <= 1:
                latency = rtsp_latency(rtf, chunk, overhead_s)
                cells.append(
                    f"{latency:.1f} s" + ("" if latency <= RTSP_LIMIT_S else " (ponad limit)")
                )
            else:
                cells.append("niestabilne (f > 1)")
        body.append(cells)
    out += table(headers, body)
    return out


def section_wer(session: Session) -> list[str]:
    out = ["## 3. Whisper: WER, czas i VRAM", ""]
    data = session.summary("E7")
    rows = [r for r in (data or {}).get("wiersze", []) if isinstance(r, dict)]
    if not rows:
        return [*out, "_Brak etapu E7._", ""]
    body = []
    for r in sorted(rows, key=lambda x: (str(x.get("model")), str(x.get("jezyk")))):
        norm = num(r.get("wer_znormalizowany"))
        raw = num(r.get("wer_surowy"))
        body.append(
            [
                str(r.get("model")),
                str(r.get("jezyk")),
                str(r.get("n", "n/d")),
                "n/d" if raw is None else f"{raw * 100:.1f}%",
                "n/d" if norm is None else f"{norm * 100:.1f}%",
                "n/d" if norm is None else ("tak" if norm <= WER_TARGET else "NIE"),
                fmt(r.get("rtf"), 3),
                fmt(r.get("vram_szczyt_mb"), 0, " MB"),
            ]
        )
    out += table(
        ["model", "język", "n", "WER surowy", "WER znorm.", f"≤ {WER_TARGET * 100:.0f}%",
         "RTF", "VRAM szczyt"],
        body,
    )  # fmt: skip
    return out


def vram_recommendation(rows: list[Json]) -> list[str]:
    """Rekomendacja na model Whisper: jednocześnie, sekwencyjnie albo nie mieści się."""
    lines: list[str] = []
    models = list(dict.fromkeys(str(r.get("model_whisper")) for r in rows))
    for model in models:
        naraz = next(
            (r for r in rows if r.get("model_whisper") == model and "naraz" in str(r.get("tryb"))),
            None,
        )
        sekw = next(
            (
                r
                for r in rows
                if r.get("model_whisper") == model and r.get("tryb") == "sekwencyjnie"
            ),
            None,
        )
        if naraz and naraz.get("miesci_sie_8gb") == "tak":
            verdict = "jednocześnie (dwa procesy mieszczą się w 8 GB)"
        elif sekw and sekw.get("miesci_sie_8gb") == "tak":
            verdict = "sekwencyjnie (naraz za dużo albo brak pomiaru)"
        elif naraz or sekw:
            verdict = "nie mieści się w 8 GB albo brak pomiaru, wymaga decyzji zespołu"
        else:
            verdict = "brak danych"
        lines.append(f"- Whisper `{model}`: {verdict}.")
    return lines


def section_vram(session: Session) -> list[str]:
    out = ["## 4. VRAM razem i rekomendacja", ""]
    data = session.summary("E4")
    rows = [r for r in (data or {}).get("wiersze", []) if isinstance(r, dict)]
    if not rows:
        return [*out, "_Brak etapu E4._", ""]
    out.append(
        f"Limit: {VRAM_LIMIT_MB:.0f} MB (RTX 3060 Ti). Konfiguracja: YuNet, model tablic, "
        "detektor tekstu i Whisper `int8_float16`; „naraz” to dwa procesy (wideo i audio)."
    )
    out.append("")
    body = [
        [
            str(r.get("model_whisper")),
            str(r.get("tryb")),
            fmt(r.get("vram_szczyt_mb"), 0, " MB"),
            str(r.get("miesci_sie_8gb", "nieznane")),
        ]
        for r in rows
    ]
    out += table(["Whisper", "tryb", "VRAM szczyt", "mieści się w 8 GB"], body)
    out.append("**Rekomendacja:**")
    out.append("")
    out += vram_recommendation(rows)
    out.append("")
    return out


def section_tiles(session: Session) -> list[str]:
    out = ["## 5. Kafelki: ms na obraz", ""]
    data = session.summary("E5")
    rows = [r for r in (data or {}).get("wiersze", []) if isinstance(r, dict)]
    if not rows:
        return [*out, "_Brak etapu E5._", ""]
    body = [
        [
            str(r.get("konfiguracja")),
            f"{r.get('wysokosc')}p",
            str(r.get("n")),
            fmt(r.get("ms_mediana"), 1),
            fmt(r.get("ms_p95"), 1),
            fmt(r.get("vram_szczyt_mb"), 0, " MB"),
        ]
        for r in sorted(
            rows,
            key=lambda x: (
                str(x.get("konfiguracja")),
                num(x.get("wysokosc")) or 0,
                num(x.get("n")) or 0,
            ),
        )
    ]
    out += table(
        ["konfiguracja", "rozdzielczość", "N", "mediana ms", "p95 ms", "VRAM szczyt"], body
    )
    overhead = [o for o in (data or {}).get("narzut_kafelkow", []) if isinstance(o, dict)]
    if overhead:
        out.append("Narzut kafelków (profil / baseline, mediana):")
        out.append("")
        out += table(
            ["rozdzielczość", "N", "profil/baseline"],
            [
                [f"{o.get('wysokosc')}p", str(o.get("n")), f"x{fmt(o.get('profil_do_baseline'))}"]
                for o in overhead
            ],
        )
    return out


def section_eval(session: Session) -> list[str]:
    out = ["## 6. Recall i precision (ewaluacja)", ""]
    data = session.summary("E6")
    rows = [r for r in (data or {}).get("wiersze", []) if isinstance(r, dict)]
    if not rows:
        return [*out, "_Brak wyników protokołu E6._", ""]
    out.append(
        "Wartość, liczebność (k/n) i 95% przedział Wilsona w nawiasie kwadratowym (w punktach "
        "procentowych). Recall IoU i precision IoU wg protokołu z `docs/zbior_testowy.md`; "
        "„pokrycie” to recall liczony pokryciem maski. Małe n daje szeroki przedział, więc "
        "wniosków nie wyciągamy z samych wartości punktowych."
    )
    out.append("")
    body = [
        [
            str(r.get("zbior")),
            str(r.get("scope")),
            str(r.get("typ")),
            str(r.get("kafelki")),
            str(r.get("przekroj")),
            fmt_cell(r.get("recall_iou")),
            fmt_cell(r.get("precision_iou")),
            fmt_cell(r.get("recall_pokrycie")),
        ]
        for r in rows
    ]
    out += table(
        [
            "zbiór",
            "scope",
            "typ",
            "kafelki",
            "rozmiar",
            "recall IoU",
            "precision IoU",
            "recall pokrycie",
        ],
        body,
    )
    return out


def section_ffmpeg(session: Session) -> list[str]:
    out = ["## 7. NVDEC i NVENC (fps całego fragmentu)", ""]
    data = session.summary("E2")
    items = [r for r in (data or {}).get("wyniki", []) if isinstance(r, dict)]
    if not items:
        return [*out, "_Brak etapu E2._", ""]
    body: list[list[str]] = []
    for item in sorted(items, key=lambda x: num(x.get("wysokosc")) or 0):
        modes = sub(item, "tryby")
        speed = sub(item, "przyspieszenie")

        def fps(name: str, modes: Json = modes) -> str:
            cell = modes.get(name)
            return fmt(cell.get("fps") if isinstance(cell, dict) else None, 1)

        body.append(
            [
                f"{item.get('wysokosc')}p"
                + (" (skalowanie syntetyczne)" if item.get("skalowanie_syntetyczne") else ""),
                fps("dekodowanie_cuvid"),
                fps("dekodowanie_cpu"),
                f"x{fmt(speed.get('dekodowanie_gpu_vs_cpu'))}",
                fps("kodowanie_nvenc"),
                fps("kodowanie_libx264"),
                f"x{fmt(speed.get('kodowanie_gpu_vs_cpu'))}",
            ]
        )
    out += table(
        ["rozdzielczość", "NVDEC fps", "dekodowanie CPU fps", "przyspieszenie", "NVENC fps",
         "libx264 fps", "przyspieszenie"],
        body,
    )  # fmt: skip
    return out


def collect_anomalies(session: Session) -> list[str]:
    found: list[str] = []
    # brakujące etapy
    for stage, name in STAGES.items():
        if stage == "E0":
            has = any(s == "E0" and r.get("status") == "ok" for s, _n, r in session.records())
        else:
            has = session.summary(stage) is not None
        if not has:
            found.append(f"Brakujący etap {stage} ({name}): brak wyniku w sesji.")
    # kroki zakończone błędem lub pominięte
    for stage, step, record in session.records():
        status = record.get("status")
        if status == "blad":
            code = sub(record, "meta").get("kod_wyjscia")
            found.append(f"Krok {stage}/{step} zakończył się błędem (kod {code}).")
        elif status == "pominiety":
            found.append(
                f"Krok {stage}/{step} pominięty: {record.get('powod', 'bez podanego powodu')}."
            )
        meta = sub(record, "meta")
        if meta.get("profil_zadany") == "gpu" and meta.get("profil_faktyczny") != "gpu":
            found.append(
                f"Profil faktyczny w {stage}/{step} to „{meta.get('profil_faktyczny')}”, "
                "a zadano gpu (wynik nie jest pomiarem GPU)."
            )
    # GPU wolniejsze niż 2x od CPU (E1)
    e1 = session.summary("E1")
    for r in (e1 or {}).get("porownanie", []):
        if not isinstance(r, dict):
            continue
        ratio = num(r.get("przyspieszenie"))
        if r.get("alarm") or ratio is None or ratio < MIN_SPEEDUP:
            reason = r.get("powod") or (
                f"GPU x{fmt(ratio)} < {MIN_SPEEDUP:g}x CPU"
                if ratio is not None
                else "brak pomiaru CPU"
            )
            found.append(f"E1 {r.get('probka')} {r.get('model')}: {reason}.")
    # ostrzeżenia etapów
    for stage in STAGES:
        data = session.summary(stage)
        for warning in (data or {}).get("ostrzezenia", []):
            if str(warning).startswith("ALARM E1"):
                continue  # policzone powyżej z wierszy
            found.append(str(warning))
    return list(dict.fromkeys(found))


def section_anomalies(session: Session) -> list[str]:
    out = ["## 8. Anomalie", ""]
    items = collect_anomalies(session)
    if not items:
        return [*out, "Brak anomalii.", ""]
    return [*out, *[f"- {item}" for item in items], ""]


def section_other(pomiary: Path) -> list[str]:
    out = ["## Dodatkowo: pliki `docs/pomiary/*.json`", ""]
    files = sorted(p for p in pomiary.glob("*.json")) if pomiary.is_dir() else []
    body: list[list[str]] = []
    for path in files:
        payload = load_json(path)
        when = "n/d"
        count = "n/d"
        if payload is not None:
            when = str(payload.get("date") or payload.get("data") or "n/d")
            for key in ("results", "rows", "wyniki"):
                if isinstance(payload.get(key), list):
                    count = str(len(payload[key]))
                    break
        body.append([f"`{path.name}`", when, count])
    out += table(["plik", "data", "wierszy"], body)
    return out


def build_report(
    session: Session, pomiary: Path = POMIARY, overhead_s: float = 0.0, label: str | None = None
) -> str:
    title = label or session.directory.name
    head = [
        f"# Podsumowanie sesji pomiarowej RTX ({title}{', quick' if session.quick else ''})",
        "",
        "Plik wygenerowany przez `scripts/rtx_podsumowanie.py` z wyników `rtx_session.py`; "
        "nie edytuj ręcznie.",
        "",
    ]
    if session.quick:
        head += [
            "> **Uwaga:** to wyniki skrócone (`--quick`), nie nadają się do wniosków "
            "o skuteczności ani wydajności.",
            "",
        ]
    parts = [
        section_rtf(session),
        section_rtsp(session, overhead_s),
        section_wer(session),
        section_vram(session),
        section_tiles(session),
        section_eval(session),
        section_ffmpeg(session),
        section_anomalies(session),
        section_other(pomiary),
    ]
    lines = head
    for part in parts:
        lines += part
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--data", help="katalog sesji RRRR-MM-DD (domyślnie najnowszy)")
    parser.add_argument("--quick", action="store_true", help="czytaj wyniki z podkatalogu quick/")
    parser.add_argument("--sessions-dir", type=Path, default=SESSIONS)
    parser.add_argument("--pomiary-dir", type=Path, default=POMIARY)
    parser.add_argument("--narzut-s", type=float, default=0.0, help="stały narzut RTSP N (s)")
    parser.add_argument("--out", type=Path, help="plik wynikowy (domyślnie docs/pomiary/...)")
    args = parser.parse_args(argv)

    sessions = find_sessions(args.sessions_dir)
    chosen = args.data or (sessions[-1] if sessions else None)
    if chosen is None or not (args.sessions_dir / chosen).is_dir():
        print(
            f"Brak sesji pomiarowej w {args.sessions_dir}. "
            "Najpierw uruchom scripts/rtx_session.py.",
            file=sys.stderr,
        )
        return 2
    session = Session(args.sessions_dir / chosen, quick=args.quick)
    report = build_report(session, args.pomiary_dir, args.narzut_s)
    suffix = "_quick" if args.quick else ""
    target = args.out or args.pomiary_dir / f"rtx_podsumowanie_{chosen}{suffix}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(report, encoding="utf-8", newline="\n")
    print(f"Zapisano {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
