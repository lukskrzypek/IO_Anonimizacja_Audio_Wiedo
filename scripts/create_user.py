"""Zakładanie kont użytkowników (jedyna droga: API nie ma endpointu tworzenia kont).

Uruchomienie z katalogu repozytorium (wymaga ANON_SECURITY_DIR i ANON_MASTER_PASSPHRASE):

    python scripts/create_user.py --login redaktor1 --role editor
    python scripts/create_user.py --login admin1 --role authorized

Bez `--login` i `--role` skrypt pyta o login i rolę (domyślnie editor).
Hasło jest pytane interaktywnie (nie trafia do historii powłoki ani do logów). Sekret TOTP
jest wypisywany na stdout RAZ; wpisz go do aplikacji uwierzytelniającej i nie zapisuj w plikach.
Kody wyjścia: 0 = konto utworzone, 1 = błąd (komunikat po polsku na stderr), 2 = błędne argumenty.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from urllib.parse import quote

_ROLES = ("editor", "authorized")
_ISSUER = "ReportersWatch"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Tworzy użytkownika (redaktor albo osoba uprawniona) i wypisuje sekret TOTP."
    )
    parser.add_argument("--login", help="Login nowego użytkownika (bez tej opcji skrypt zapyta).")
    parser.add_argument(
        "--role",
        choices=_ROLES,
        help="Rola: editor albo authorized (odzyskiwanie oryginałów); bez opcji skrypt zapyta.",
    )
    args = parser.parse_args(argv)
    try:
        interactive = args.login is None  # tryb pytań; z --login rola domyślnie editor
        login = (args.login or input("Login: ")).strip()
        role = args.role
        if role is None:
            role = (
                input("Rola (editor/authorized) [editor]: ").strip() if interactive else ""
            ) or "editor"
    except EOFError:
        print("Brak danych wejściowych. Konto nie zostało utworzone.", file=sys.stderr)
        return 1
    if role not in _ROLES:
        print(f"Nieznana rola '{role}'. Dozwolone: editor, authorized.", file=sys.stderr)
        return 2

    import security  # import tutaj: --help działa bez zależności i bez konfiguracji

    password = getpass.getpass("Hasło: ")
    if password != getpass.getpass("Powtórz hasło: "):
        print("Hasła się różnią. Konto nie zostało utworzone.", file=sys.stderr)
        return 1
    try:
        security.configure()
        secret = security.create_user(login, password, role)
    except security.UserExistsError:
        print("Użytkownik o takim loginie już istnieje.", file=sys.stderr)
        return 1
    except security.ConfigError as exc:
        print(f"Błąd konfiguracji: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Niepoprawne dane: {exc}", file=sys.stderr)
        return 1
    finally:
        security.reset()

    print(f"Konto '{login}' ({role}) utworzone.")
    print(f"Sekret TOTP (wpisz do aplikacji, nie zapisuj): {secret}")
    print("URI do aplikacji uwierzytelniającej (kod QR lub wpis ręczny):")
    print(f"otpauth://totp/{_ISSUER}:{quote(login)}?secret={secret}&issuer={_ISSUER}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
