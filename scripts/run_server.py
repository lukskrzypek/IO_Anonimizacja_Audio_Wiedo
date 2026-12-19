#!/usr/bin/env python3
"""Uruchamia serwer API z hasłem głównym magazynu mapowań.

    python scripts/run_server.py [--host 127.0.0.1] [--port 8000]

Hasło główne (z niego powstaje klucz AES-256-GCM) jest pytane przez ``getpass``. Do testów i skryptu
demo można je podać w ``ANON_MASTER_PASSPHRASE``; skrypt od razu usuwa je ze środowiska procesu i
trzyma tylko w pamięci. Hasło nie jest logowane ani zapisywane na dysku. Worker dostaje je
wyłącznie w zmiennej środowiskowej swojego podprocesu (nie w argumentach).

Wymagane: ``ANON_SECURITY_DIR`` (użytkownicy, mapowania, audyt; osobno od ``ANON_DATA_DIR``).
Brak hasła albo złe hasło kończy start z komunikatem po polsku (kod 2).
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

ENV_PASS = "ANON_MASTER_PASSPHRASE"  # noqa: S105 (nazwa zmiennej, nie sekret)


def _stop(message: str) -> int:
    print(f"BŁĄD: {message}", file=sys.stderr)
    return 2


def _read_passphrase(*, prompt: bool) -> str:
    from_env = os.environ.pop(ENV_PASS, "")  # nie zostaje w środowisku procesu
    if from_env:
        return from_env
    if not prompt or not sys.stdin.isatty():  # NUL w Windows bywa "tty": --no-prompt jest pewne
        return ""
    return getpass.getpass("Hasło główne magazynu (nie będzie wyświetlane): ")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument(
        "--no-prompt",
        action="store_true",
        help="nie pytaj o hasło (automatyzacja): bez ANON_MASTER_PASSPHRASE serwer nie startuje",
    )
    args = parser.parse_args(argv)

    import uvicorn

    import security
    from api import queue as api_queue
    from core import datadir
    from security.errors import ConfigError

    if not os.environ.get(datadir.ENV_SECURITY_DIR):
        return _stop("Ustaw ANON_SECURITY_DIR (katalog użytkowników, mapowań i audytu).")
    try:
        datadir.ensure_layout()
    except datadir.DataDirError as exc:
        return _stop(str(exc))

    passphrase = _read_passphrase(prompt=not args.no_prompt)
    if not passphrase:
        return _stop(
            "Brak hasła głównego magazynu. Serwer nie wystartuje bez niego. Uruchom skrypt w "
            "terminalu i wpisz hasło albo ustaw ANON_MASTER_PASSPHRASE (tylko testy i demo)."
        )
    try:
        security.configure(passphrase=passphrase)  # sprawdza hasło względem magazynu
    except ConfigError:
        return _stop("Błędne hasło główne albo niedostępny magazyn bezpieczeństwa.")
    finally:
        security.reset()  # lifespan API skonfiguruje moduł ponownie
    api_queue.set_passphrase(passphrase)
    del passphrase

    from api.main import app

    print(f"Dane zadań: {datadir.job_data_dir()}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
