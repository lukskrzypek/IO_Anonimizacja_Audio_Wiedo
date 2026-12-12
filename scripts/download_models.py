#!/usr/bin/env python3
"""Pobiera modele potrzebne w profilu (jedyny krok wymagający sieci) do katalogu `models/`.

    python scripts/download_models.py --profile dev     # YuNet + Whisper base
    python scripts/download_models.py --profile gpu     # YuNet + Whisper small

- YuNet: plik ONNX z `opencv/opencv_zoo` pod przypiętym commitem.
- Whisper: konwersja CTranslate2 z Hugging Face (`Systran/faster-whisper-*`) w przypiętej rewizji,
  w układzie cache huggingface_hub, który czyta `faster_whisper` (`ANON_AUDIO_MODEL_DIR=models`).
- Skróty SHA-256 są odczytywane z `docs/decyzje.md` (sekcja "Modele pobierane przez
  scripts/download_models.py"): ta tabela jest jedynym źródłem prawdy, w kodzie ich nie ma.
- Idempotentnie: plik o zgodnym skrócie nie jest pobierany ani nadpisywany. Plik o niezgodnym
  skrócie jest odrzucany (pobranie trafia do pliku tymczasowego, który jest usuwany).
- Wagi YOLOX (tablice) NIE są pobierane: jeszcze ich nie ma.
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
YUNET_URL = (
    f"https://raw.githubusercontent.com/opencv/opencv_zoo/{YUNET_COMMIT}"
    f"/models/face_detection_yunet/{YUNET_FILE}"
)
YUNET_LICENSE_URL = (
    f"https://github.com/opencv/opencv_zoo/blob/{YUNET_COMMIT}/models/face_detection_yunet/LICENSE"
)

# profil -> rozmiar Whispera
PROFILE_WHISPER = {"dev": "base", "gpu": "small"}
WHISPER_REPOS: dict[str, tuple[str, str]] = {
    # rozmiar -> (repozytorium HF, przypięta rewizja = commit)
    "base": ("Systran/faster-whisper-base", "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"),
    "small": ("Systran/faster-whisper-small", "536b0662742c02347bc0e980a01041f333bce120"),
}
WHISPER_FILES = ("config.json", "model.bin", "tokenizer.json", "vocabulary.txt")

_HASH_ROW = re.compile(r"^\|\s*`([^`]+)`\s*\|\s*`([0-9a-fA-F]{64})`")

LICENSES = {
    "yunet": (
        "YuNet (OpenCV Zoo): MIT. UWAGA: wagi trenowano na WIDER FACE (CC-BY-NC-ND-4.0); "
        "status prawny wag jest niejasny (otwarty [PROBLEM], docs/decyzje.md)."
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


def _snapshot_dir(models_dir: Path, repo: str, revision: str) -> Path:
    return models_dir / f"models--{repo.replace('/', '--')}" / "snapshots" / revision


def whisper_verified(models_dir: Path, size: str, hashes: dict[str, str]) -> bool:
    repo, revision = WHISPER_REPOS[size]
    snap = _snapshot_dir(models_dir, repo, revision)
    for name in WHISPER_FILES:
        p = snap / name
        if not p.exists() or sha256_of(p) != _expected(hashes, f"faster-whisper-{size}/{name}"):
            return False
    return (snap.parent.parent / "refs" / "main").exists()


def download_whisper(models_dir: Path, size: str, hashes: dict[str, str]) -> Result:
    if size not in WHISPER_REPOS:
        raise DownloadError(f"Nieobsługiwany rozmiar Whispera: {size}.")
    repo, revision = WHISPER_REPOS[size]
    expected = {n: _expected(hashes, f"faster-whisper-{size}/{n}") for n in WHISPER_FILES}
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
            allow_patterns=list(WHISPER_FILES),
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


def run(profile: str, models_dir: Path, decyzje: Path = DECYZJE) -> list[Result]:
    hashes = load_hashes(decyzje)
    results: list[Result] = []
    for label, step in (
        ("YuNet", lambda: download_yunet(models_dir, hashes)),
        (
            f"Whisper {PROFILE_WHISPER[profile]}",
            lambda: download_whisper(models_dir, PROFILE_WHISPER[profile], hashes),
        ),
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
    a = ap.parse_args(argv)
    try:
        run(a.profile, Path(a.dir))
    except DownloadError as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:  # sieć, dysk
        print(f"Błąd sieci lub dysku: {exc}", file=sys.stderr)
        return 1
    print("\nLicencje:")
    print(f"- {LICENSES['yunet']}\n  tekst: {YUNET_LICENSE_URL}")
    print(f"- {LICENSES['whisper']}")
    print("- Wagi YOLOX (tablice): nie pobrano, jeszcze ich nie ma.")
    print(f"\nUstaw: $env:ANON_AUDIO_MODEL_DIR = '{a.dir}'")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
