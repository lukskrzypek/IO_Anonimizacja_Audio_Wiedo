#!/usr/bin/env python3
"""Pobiera modele potrzebne w profilu (jedyny krok wymagający sieci) do katalogu `models/`.

    python scripts/download_models.py --profile dev  # YuNet + tekst + tablice t-640 + Whisper base
    python scripts/download_models.py --profile gpu  # YuNet + tekst + tablice s-608 + Whisper small

- YuNet i detektor tekstu (PP-OCRv3 DB): pliki ONNX z `opencv/opencv_zoo` pod przypiętym commitem.
- Whisper: konwersja CTranslate2 z Hugging Face (`Systran/faster-whisper-*`) w przypiętej rewizji,
  w układzie cache huggingface_hub, który czyta `faster_whisper` (`ANON_AUDIO_MODEL_DIR=models`).
- Skróty SHA-256 są odczytywane z `docs/decyzje.md` (sekcja "Modele pobierane przez
  scripts/download_models.py"): ta tabela jest jedynym źródłem prawdy, w kodzie ich nie ma.
- Idempotentnie: plik o zgodnym skrócie nie jest pobierany ani nadpisywany. Plik o niezgodnym
  skrócie jest odrzucany (pobranie trafia do pliku tymczasowego, który jest usuwany).
- Tablice (A3.4): wagi YOLOv9 ONNX z wydania `assets` pakietu open-image-models (dev: t-640,
  gpu: s-608). Wagi YOLOX (rezerwa) NIE są pobierane.
- Na końcu wypisuje licencje; wagi Whispera i YuNet mają ograniczenia opisane w `docs/decyzje.md`.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DECYZJE = ROOT / "docs" / "decyzje.md"

YUNET_COMMIT = "48b10fa505aeb51fbd127fc60a5c660040e823b7"  # opencv_zoo
YUNET_FILE = "face_detection_yunet_2023mar.onnx"
# .onnx w opencv_zoo to Git LFS: raw.githubusercontent.com oddaje 131-bajtowy wskaźnik, więc media.
YUNET_URL = (
    f"https://media.githubusercontent.com/media/opencv/opencv_zoo/{YUNET_COMMIT}"
    f"/models/face_detection_yunet/{YUNET_FILE}"
)
YUNET_LICENSE_URL = (
    f"https://github.com/opencv/opencv_zoo/blob/{YUNET_COMMIT}/models/face_detection_yunet/LICENSE"
)

TEXTDET_FILE = "text_detection_en_ppocrv3_2023may.onnx"  # PP-OCRv3 DB; plik cn jest identyczny
# Pliki .onnx w opencv_zoo leżą w Git LFS: raw.githubusercontent.com daje tylko wskaźnik.
TEXTDET_URL = (
    f"https://media.githubusercontent.com/media/opencv/opencv_zoo/{YUNET_COMMIT}"
    f"/models/text_detection_ppocr/{TEXTDET_FILE}"
)
TEXTDET_LICENSE_URL = (
    f"https://github.com/opencv/opencv_zoo/blob/{YUNET_COMMIT}/models/text_detection_ppocr/LICENSE"
)

PLATES_URL_BASE = "https://github.com/ankandrew/open-image-models/releases/download/assets"
# profil -> plik wag tablic (nazwy takie same jak w config/profiles.yaml)
PROFILE_PLATES = {
    "dev": "yolo-v9-t-640-license-plates-end2end.onnx",
    "gpu": "yolo-v9-s-608-license-plates-end2end.onnx",
}

# profil -> rozmiar Whispera
PROFILE_WHISPER = {"dev": "base", "gpu": "small"}
WHISPER_REPOS: dict[str, tuple[str, str]] = {
    # rozmiar -> (repozytorium HF, przypięta rewizja = commit)
    "base": ("Systran/faster-whisper-base", "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"),
    "small": ("Systran/faster-whisper-small", "536b0662742c02347bc0e980a01041f333bce120"),
    "medium": ("Systran/faster-whisper-medium", "08e178d48790749d25932bbc082711ddcfdfbc4f"),
    "large-v3": ("Systran/faster-whisper-large-v3", "edaa852ec7e145841d8ffdb056a99866b5f0a478"),
}
WHISPER_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")
# wyjątki od WHISPER_FILES (large-v3 ma słownik JSON i preprocessor_config.json)
WHISPER_FILES_BY_SIZE: dict[str, tuple[str, ...]] = {
    "large-v3": (
        "config.json",
        "model.bin",
        "preprocessor_config.json",
        "tokenizer.json",
        "vocabulary.json",
    ),
}


def whisper_files(size: str) -> tuple[str, ...]:
    return WHISPER_FILES_BY_SIZE.get(size, WHISPER_FILES)


_HASH_ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*`([0-9a-fA-F]{64})`")

LICENSES = {
    "yunet": (
        "YuNet (OpenCV Zoo): MIT. UWAGA: wagi trenowano na WIDER FACE (CC-BY-NC-ND-4.0); "
        "status prawny wag jest niejasny (otwarty [PROBLEM], docs/decyzje.md)."
    ),
    "textdet": (
        "Detektor tekstu PP-OCRv3 (opencv_zoo): Apache-2.0; dane treningowe PP-OCR "
        "niepotwierdzone (docs/decyzje.md)."
    ),
    "plates": (
        "Wagi tablic (open-image-models): pakiet MIT; wagi pochodne YOLOv9 (GPL-3.0, "
        "dozwolone w projekcie akademickim); licencji wag i danych treningowych autorzy "
        "nie podają: niepotwierdzone (docs/decyzje.md)."
    ),
    "whisper": (
        "Whisper (OpenAI) i konwersje Systran/faster-whisper-*: MIT wg karty modelu na "
        "Hugging Face; nie potwierdzono licencji danych treningowych (docs/decyzje.md)."
    ),
}


class DownloadError(Exception):
    """Błąd pobierania lub weryfikacji (komunikat po polsku)."""


@dataclass(frozen=True)
class Result:
    name: str
    status: str  # "ok (już było)" | "pobrano"
    path: Path


def load_hashes(decyzje: Path = DECYZJE) -> dict[str, str]:
    """Klucz (np. `yunet/<plik>` albo `faster-whisper-base/model.bin`) -> SHA-256 (małe litery)."""
    if not decyzje.exists():
        raise DownloadError(f"Brak pliku {decyzje}: nie ma skąd wziąć skrótów SHA-256.")
    hashes: dict[str, str] = {}
    for line in decyzje.read_text(encoding="utf-8").splitlines():
        m = _HASH_ROW.match(line)
        if m:
            hashes[m.group(1)] = m.group(2).lower()
    return hashes


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _expected(hashes: dict[str, str], key: str) -> str:
    try:
        return hashes[key]
    except KeyError:
        raise DownloadError(f"Brak skrótu SHA-256 dla '{key}' w docs/decyzje.md.") from None


def fetch_verified(url: str, dest: Path, expected: str) -> bool:
    """Pobiera `url` do `dest` ze sprawdzeniem SHA-256. Zwraca True, gdy pobrano.

    Zgodny plik już istniejący nie jest dotykany. Niezgodny istniejący plik NIE jest nadpisywany
    po cichu: pobranie najpierw trafia do pliku tymczasowego i zastępuje go dopiero po weryfikacji.
    """
    if dest.exists() and sha256_of(dest) == expected:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=dest.parent, suffix=".part")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as out, urllib.request.urlopen(url, timeout=60) as resp:  # noqa: S310
            while chunk := resp.read(1 << 20):
                out.write(chunk)
        got = sha256_of(tmp)
        if got != expected:
            raise DownloadError(
                f"Skrót SHA-256 pliku {dest.name} się nie zgadza (oczekiwano {expected}, "
                f"jest {got}). Plik odrzucony."
            )
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    return True


def download_yunet(models_dir: Path, hashes: dict[str, str]) -> Result:
    expected = _expected(hashes, f"yunet/{YUNET_FILE}")
    dest = models_dir / YUNET_FILE
    got = fetch_verified(YUNET_URL, dest, expected)
    return Result("YuNet", "pobrano" if got else "ok (już było)", dest)


def download_textdet(models_dir: Path, hashes: dict[str, str]) -> Result:
    expected = _expected(hashes, f"textdet/{TEXTDET_FILE}")
    dest = models_dir / TEXTDET_FILE
    got = fetch_verified(TEXTDET_URL, dest, expected)
    return Result("Detektor tekstu", "pobrano" if got else "ok (już było)", dest)


def download_plates(models_dir: Path, profile: str, hashes: dict[str, str]) -> Result:
    name = PROFILE_PLATES[profile]
    dest = models_dir / name
    got = fetch_verified(f"{PLATES_URL_BASE}/{name}", dest, _expected(hashes, f"plates/{name}"))
    return Result("Tablice", "pobrano" if got else "ok (już było)", dest)


def _snapshot_dir(models_dir: Path, repo: str, revision: str) -> Path:
    return models_dir / f"models--{repo.replace('/', '--')}" / "snapshots" / revision


def whisper_verified(models_dir: Path, size: str, hashes: dict[str, str]) -> bool:
    repo, revision = WHISPER_REPOS[size]
    snap = _snapshot_dir(models_dir, repo, revision)
    for name in whisper_files(size):
        p = snap / name
        if not p.exists() or sha256_of(p) != _expected(hashes, f"faster-whisper-{size}/{name}"):
            return False
    return (snap.parent.parent / "refs" / "main").exists()


def download_whisper(models_dir: Path, size: str, hashes: dict[str, str]) -> Result:
    if size not in WHISPER_REPOS:
        raise DownloadError(f"Nieobsługiwany rozmiar Whispera: {size}.")
    repo, revision = WHISPER_REPOS[size]
    expected = {n: _expected(hashes, f"faster-whisper-{size}/{n}") for n in whisper_files(size)}
    snap = _snapshot_dir(models_dir, repo, revision)
    if whisper_verified(models_dir, size, hashes):
        return Result(f"Whisper {size}", "ok (już było)", snap)

    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from huggingface_hub import snapshot_download

    path = Path(
        snapshot_download(
            repo,
            revision=revision,  # commit, nie gałąź
            cache_dir=str(models_dir),
            allow_patterns=list(whisper_files(size)),
        )
    )
    for name, want in expected.items():
        got = sha256_of(path / name)
        if got != want:
            raise DownloadError(
                f"Skrót SHA-256 pliku {repo}/{name} się nie zgadza "
                f"(oczekiwano {want}, jest {got}). "
                f"Usuń katalog {path.parent.parent} i spróbuj ponownie."
            )
    # `faster_whisper` rozwiązuje model przez ref `main`; przy pobraniu po commicie hf go nie
    # zapisuje.
    refs = path.parent.parent / "refs"
    refs.mkdir(parents=True, exist_ok=True)
    (refs / "main").write_text(revision, encoding="utf-8")
    return Result(f"Whisper {size}", "pobrano", path)


def whisper_info(size: str, models_dir: Path) -> str:
    """Rewizja, rozmiar `model.bin` na dysku i licencja (do wydruku)."""
    repo, revision = WHISPER_REPOS[size]
    model_bin = _snapshot_dir(models_dir, repo, revision) / "model.bin"
    mb = f"{model_bin.stat().st_size / 1024**2:.0f} MB" if model_bin.exists() else "n/d"
    return f"{repo} @ {revision[:12]}, model.bin {mb}, licencja MIT wg karty modelu"


def run(
    profile: str, models_dir: Path, decyzje: Path = DECYZJE, extra_whisper: tuple[str, ...] = ()
) -> list[Result]:
    hashes = load_hashes(decyzje)
    results: list[Result] = []
    extras = tuple(
        (f"Whisper {size}", lambda size=size: download_whisper(models_dir, size, hashes))
        for size in extra_whisper
        if size != PROFILE_WHISPER[profile]
    )
    for label, step in (
        ("YuNet", lambda: download_yunet(models_dir, hashes)),
        ("Detektor tekstu", lambda: download_textdet(models_dir, hashes)),
        ("Tablice", lambda: download_plates(models_dir, profile, hashes)),
        (
            f"Whisper {PROFILE_WHISPER[profile]}",
            lambda: download_whisper(models_dir, PROFILE_WHISPER[profile], hashes),
        ),
        *extras,
    ):
        t0 = time.perf_counter()
        res = step()
        print(f"{label}: {res.status} -> {res.path}")
        print(f"perf download_models step={label} took={time.perf_counter() - t0:.1f}s")
        results.append(res)
    return results


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--profile", required=True, choices=sorted(PROFILE_WHISPER))
    ap.add_argument(
        "--dir", default=str(ROOT / "models"), help="katalog docelowy (domyślnie models/)"
    )
    ap.add_argument(
        "--whisper-extra",
        default="",
        help="dodatkowe rozmiary Whispera po przecinku (np. base,medium,large-v3; do pomiarów WER)",
    )
    a = ap.parse_args(argv)
    models_dir = Path(a.dir).resolve()
    extra = tuple(s.strip() for s in a.whisper_extra.split(",") if s.strip())
    unknown = [s for s in extra if s not in WHISPER_REPOS]
    if unknown:
        print(
            f"Błąd: nieobsługiwane rozmiary Whispera: {unknown}; "
            f"dostępne: {sorted(WHISPER_REPOS)}.",
            file=sys.stderr,
        )
        return 1
    try:
        results = run(a.profile, models_dir, extra_whisper=extra)
    except DownloadError as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:  # sieć, dysk
        print(f"Błąd sieci lub dysku: {exc}", file=sys.stderr)
        return 1
    except ImportError as exc:  # huggingface_hub: brak extra `audio`
        print(
            f"Błąd: brak pakietu ({exc.name}). Zainstaluj extras zgodnie z README, "
            'np. pip install -e ".[dev,vision,audio,plates,cpu]".',
            file=sys.stderr,
        )
        return 1
    print(f"\nPodsumowanie (profil {a.profile}, katalog {models_dir}):")
    for r in results:
        print(f"  [OK] {r.name}: {r.status}")
    print("\nLicencje:")
    print(f"- {LICENSES['yunet']}\n  tekst: {YUNET_LICENSE_URL}")
    print(f"- {LICENSES['textdet']}\n  tekst: {TEXTDET_LICENSE_URL}")
    print(f"- {LICENSES['whisper']}")
    for size in sorted({PROFILE_WHISPER[a.profile], *extra}):
        print(f"  * {whisper_info(size, models_dir)}")
    print(f"- {LICENSES['plates']}")
    print("\nUstaw zmienne środowiskowe (w każdej nowej sesji PowerShell):")
    print(f"  $env:APP_PROFILE = '{a.profile}'")
    print(
        "  ANON_AUDIO_MODEL_DIR jest opcjonalna: bez niej audio używa "
        f"{models_dir} (gdy katalog istnieje)."
    )
    print(f"  $env:ANON_AUDIO_MODEL_DIR = '{models_dir}'   # tylko przy innej ścieżce")
    print(
        "Ścieżki modeli wideo (YuNet, tekst, tablice) są w config/profiles.yaml "
        "(względem katalogu repo), osobnych zmiennych nie wymagają."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
