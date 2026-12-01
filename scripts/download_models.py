"""Szkielet pobierania modeli. Samo pobieranie dojdzie w tygodniu 2.

Uruchomienie z katalogu repozytorium:

    python scripts/download_models.py --profile dev
    python scripts/download_models.py --profile gpu
"""

from __future__ import annotations

import argparse
import sys

# TODO(tydzień 2): pobrać modele z docs/decyzje.md do katalogu models/ (poza repo).
# Profil dev: małe warianty na CPU. Profil gpu: większe warianty pod CUDA.
# Nie logować ścieżek z danymi osobowymi. Nie zapisywać sekretów.

_PROFILES = ("dev", "gpu")
_NOT_READY = (
    "Pobieranie modeli nie jest jeszcze zaimplementowane (tydzień 2). "
    "Szkielet przyjmuje profil, ale nic nie ściąga."
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Szkielet pobierania modeli dla profilu dev (CPU) albo gpu (CUDA). "
            "Na razie nic nie pobiera: właściwe adresy i pliki dojdą w tygodniu 2."
        )
    )
    parser.add_argument(
        "--profile",
        required=True,
        choices=_PROFILES,
        help="Profil modeli: dev (małe, CPU) albo gpu (większe, CUDA).",
    )
    parser.parse_args(argv)
    print(_NOT_READY, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
