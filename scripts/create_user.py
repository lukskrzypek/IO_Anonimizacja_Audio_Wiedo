"""Szkielet kont użytkowników. Tworzenie kont i sekret TOTP należą do modułu security (B).

Uruchomienie z katalogu repozytorium:

    python scripts/create_user.py --login redaktor1 --role editor
    python scripts/create_user.py --login admin1 --role authorized
"""

from __future__ import annotations

import argparse
import sys

# TODO(moduł security, B): wywołać create_user z CONTRACTS.md (sekcja bezpieczeństwa),
# zapisać konto w lokalnym magazynie i wypisać sekret TOTP do aplikacji uwierzytelniającej.
# Hasła i sekrety nie mogą trafić do logów ani do repozytorium.

_ROLES = ("editor", "authorized")
_NOT_READY = (
    "Tworzenie użytkownika nie jest jeszcze zaimplementowane (moduł security). "
    "Szkielet sprawdza argumenty, ale nie zakłada konta i nie wypisuje sekretu 2FA."
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Szkielet utworzenia użytkownika (redaktor albo osoba uprawniona). "
            "Nie zakłada konta i nie generuje sekretu TOTP — to zrobi moduł security."
        )
    )
    parser.add_argument("--login", required=True, help="Login nowego użytkownika.")
    parser.add_argument(
        "--role",
        required=True,
        choices=_ROLES,
        help="Rola: editor (redaktor) albo authorized (osoba uprawniona do odzyskania oryginału).",
    )
    parser.parse_args(argv)
    print(_NOT_READY, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
