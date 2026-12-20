"""Katalog danych zadań (ANON_DATA_DIR) i jego rozdzielenie od magazynu bezpieczeństwa.

Dwa różne katalogi, nie mylić:

* ``ANON_DATA_DIR`` (domyślnie ``data/runtime``): wszystko, co należy do zadań z API:
  ``jobs/<job_id>/`` (wejście, wynik, stan), ``tmp/`` (uploady w toku) i ``logs/`` (stosy błędów
  workera). Jedyny katalog danych zadań.
* ``data_dir`` z profilu (``config/profiles.yaml``): tylko pliki tymczasowe pipeline
  (``job-*`` w trakcie przetwarzania; kasowane po zakończeniu etapu).
* ``ANON_SECURITY_DIR``: użytkownicy, magazyn mapowań, audyt. Osobno, nigdy wewnątrz danych zadań.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

ENV_DATA_DIR = "ANON_DATA_DIR"
ENV_SECURITY_DIR = "ANON_SECURITY_DIR"
DEFAULT_DATA_DIR = Path("data") / "runtime"
REPO_ROOT = Path(__file__).resolve().parents[2]
MIN_FREE_BYTES = 1024**3  # ostrzeżenie dla doctor.py: poniżej 1 GB wolnego miejsca


class DataDirError(Exception):
    """Zły układ katalogów danych. Komunikat po polsku."""


def _absolute(raw: str | os.PathLike[str]) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = REPO_ROOT / path
    return path.resolve()


def job_data_dir() -> Path:
    """``ANON_DATA_DIR`` (lub ``data/runtime``) jako ścieżka bezwzględna (od korzenia repo)."""
    raw = os.environ.get(ENV_DATA_DIR, "").strip()
    return _absolute(raw if raw else DEFAULT_DATA_DIR)


def security_data_dir() -> Path | None:
    raw = os.environ.get(ENV_SECURITY_DIR, "").strip()
    return _absolute(raw) if raw else None


def jobs_root() -> Path:
    return job_data_dir() / "jobs"


def tmp_root() -> Path:
    return job_data_dir() / "tmp"


def logs_root() -> Path:
    return job_data_dir() / "logs"


def published_root() -> Path:
    return job_data_dir() / "published"


def _inside(child: Path, parent: Path) -> bool:
    return child == parent or parent in child.parents


def check_separation(data: Path, security: Path | None) -> None:
    """Magazyn bezpieczeństwa nie może leżeć w danych zadań (ani odwrotnie)."""
    if security is None:
        return
    if _inside(security, data) or _inside(data, security):
        raise DataDirError(
            "Katalog magazynu bezpieczeństwa (ANON_SECURITY_DIR) nie może leżeć wewnątrz "
            "katalogu danych zadań (ANON_DATA_DIR) ani go zawierać. Wskaż osobne katalogi."
        )


def ensure_layout() -> Path:
    """Tworzy katalogi robocze i sprawdza rozdzielenie od magazynu. Zwraca katalog danych."""
    data = job_data_dir()
    check_separation(data, security_data_dir())
    for sub in (jobs_root(), tmp_root(), logs_root(), published_root()):
        sub.mkdir(parents=True, exist_ok=True)
    return data


def free_bytes(path: Path) -> int:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return shutil.disk_usage(probe).free
