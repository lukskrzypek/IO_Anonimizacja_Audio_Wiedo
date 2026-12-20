#!/usr/bin/env python3
"""Przygotowanie pokazu: konta demo, nagrania, doctor, komendy startu serwera.

    python scripts/prepare_demo.py
    python scripts/prepare_demo.py --force
    python scripts/prepare_demo.py --data-dir data/demo-test

Tworzy użytkowników ``editor`` i ``authorized`` w katalogu demo. Hasła, sekrety 2FA i URI
``otpauth://`` nie są wypisywane: zostają w lokalnym pliku poświadczeń (poza repo).
Ponowne uruchomienie nie nadpisuje istniejących kont (chyba że ``--force``).
``--data-dir`` wskazuje KORZEŃ (domyślnie ``data/demo-runtime/``); w nim rodzeństwem:
``jobs/`` (ANON_DATA_DIR), ``security/`` (ANON_SECURITY_DIR, także ``demo_credentials.json``),
``logs/``, ``live/``, ``set_env.ps1``. Inny korzeń izoluje konta i plik haseł.

Kod wyjścia: 0 = gotowe, 1 = brak nagrań, błąd kont albo doctor zgłosił BRAK.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from demo_common import (
    BACKUP_LANGUAGE,
    DEMO_USERS,
    HOST,
    PORT,
    PROFILE,
    ROOT,
    activate_layout,
    apply_demo_env,
    current_layout,
    find_demo_recordings,
    layout_from_data_dir,
    live_clip_path,
    load_credentials,
    passphrase_console_hint,
    powershell_env_lines,
    random_secret,
    restrict_secret_dir,
    save_credentials,
    secret_perm_note,
    user_exists,
    write_set_env_ps1,
)

PASSWORD_LEN = 16
PASSPHRASE_LEN = 20


def _print(msg: str) -> None:
    print(msg, flush=True)


def _ensure_dirs() -> None:
    layout = current_layout()
    layout.root.mkdir(parents=True, exist_ok=True)
    layout.data_dir.mkdir(parents=True, exist_ok=True)
    layout.security_dir.mkdir(parents=True, exist_ok=True)
    layout.live_dir.mkdir(parents=True, exist_ok=True)
    layout.precompute_log.parent.mkdir(parents=True, exist_ok=True)
    restrict_secret_dir(layout.security_dir)
    restrict_secret_dir(layout.data_dir)


def _wipe_security_dir() -> None:
    security_dir = current_layout().security_dir
    if security_dir.exists():
        shutil.rmtree(security_dir)
    security_dir.mkdir(parents=True, exist_ok=True)
    restrict_secret_dir(security_dir)


def _new_credentials() -> dict[str, Any]:
    users: dict[str, dict[str, str]] = {}
    for login, role in DEMO_USERS:
        users[login] = {
            "role": role,
            "password": random_secret(PASSWORD_LEN),
            "totp_secret": "",
        }
    return {"master_passphrase": random_secret(PASSPHRASE_LEN), "users": users}


def _create_accounts(creds: dict[str, Any], *, force: bool) -> dict[str, Any]:
    """Tworzy brakujące konta. Sekrety nie trafiają na konsolę."""
    sys.path.insert(0, str(ROOT / "src"))
    import security

    apply_demo_env(creds)
    security.configure()
    layout = current_layout()
    try:
        for login, role in DEMO_USERS:
            exists = user_exists(layout.security_dir, login)
            entry = creds["users"][login]
            if exists and not force:
                _print(
                    f"Konto '{login}' ({role}) już istnieje — pomijam "
                    "(użyj --force, aby utworzyć nowe)."
                )
                continue
            if exists and force:
                _print(
                    f"Konto '{login}' istnieje, ale --force wyczyścił magazyn wcześniej; "
                    "tworzę ponownie."
                )
            secret = security.create_user(login, str(entry["password"]), role)
            entry["totp_secret"] = secret
            _print(f"Konto '{login}' ({role}) utworzone.")
            _print(
                "  Hasło i sekret TOTP zapisane w pliku poświadczeń (nie są wypisywane w konsoli)."
            )
    finally:
        security.reset()
    return creds


def _check_recordings() -> int:
    missing = 0
    found = find_demo_recordings()
    for stem, path in found.items():
        if path is None:
            _print(f"BRAK nagrania data/samples/{stem}.* (MP4/MOV/MP3).")
            missing += 1
        else:
            _print(f"Nagranie {stem}: {path.name} ({path.stat().st_size} B)")
    return missing


def _make_live_clip(source: Path, *, force: bool) -> None:
    dest = live_clip_path()
    if dest.is_file() and dest.stat().st_size > 0 and not force:
        _print(f"Klip na żywo już jest: {dest}")
        return
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        _print("UWAGA: brak ffmpeg — nie utworzono 10-sekundowego klipu na żywo.")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-v",
        "error",
        "-ss",
        "0",
        "-t",
        "10",
        "-i",
        str(source),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-c:a",
        "aac",
        str(dest),
    ]
    result = subprocess.run(  # noqa: S603
        cmd,
        cwd=ROOT,
        check=False,
        timeout=120,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode == 0 and dest.is_file():
        _print(f"Klip na żywo (10 s, poza repo): {dest}")
    else:
        _print("UWAGA: nie udało się wyciąć klipu 10 s (ffmpeg). Komenda w docs/demo.md.")


def _run_doctor() -> int:
    layout = current_layout()
    env = os.environ.copy()
    env.update(
        {
            "APP_PROFILE": PROFILE,
            "ANON_DATA_DIR": str(layout.data_dir),
            "ANON_SECURITY_DIR": str(layout.security_dir),
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
        }
    )
    _print("\n--- scripts/doctor.py ---")
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "scripts" / "doctor.py"), "--profile", PROFILE],
        cwd=ROOT,
        env=env,
        check=False,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return int(result.returncode)


def _print_start() -> None:
    layout = current_layout()
    _print("\nUstaw w tej sesji PowerShell (bez hasła w konsoli):")
    for line in powershell_env_lines():
        _print(f"  {line}")
    _print(f"  albo: . {layout.set_env_ps1}")
    _print(f"\n{passphrase_console_hint()}")
    _print("\nUruchomienie serwera na prawdziwych danych:")
    _print("  python scripts/run_server.py")
    _print(f"GUI: http://{HOST}:{PORT}/")
    _print(f"Korzeń demo: {layout.root}")
    _print(f"Katalog zadań demo: {layout.data_dir}")
    _print(f"Magazyn kont demo: {layout.security_dir}")
    _print(
        f"Hasła kont, sekrety 2FA i hasło główne są w pliku lokalnym {layout.creds_file} "
        "(poza repo). Nie commituj go, nie wklejaj do STATUS.md i nie wysyłaj poza ten komputer."
    )
    _print(secret_perm_note())
    precompute = "python scripts/precompute_demo.py"
    if layout.isolated:
        precompute += f" --data-dir {layout.root}"
    _print(f"Wynik zapasowy na noc: {precompute}   Przed pokazem: python scripts/demo_check.py")
    _print(f"Język nagrań prowadzącego w GUI: angielski ({BACKUP_LANGUAGE}).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="nowe konta i hasła; zadania w ANON_DATA_DIR zostają",
    )
    parser.add_argument(
        "--data-dir",
        default="data/demo-runtime",
        help="korzeń pokazu/próby: jobs/, security/, logs/, live/ (domyślnie data/demo-runtime)",
    )
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    previous = activate_layout(layout_from_data_dir(args.data_dir))
    try:
        return _main_with_layout(args)
    finally:
        activate_layout(previous)


def _main_with_layout(args: argparse.Namespace) -> int:
    layout = current_layout()
    _print(f"prepare_demo: profil {PROFILE}, katalog {ROOT}, dane {layout.data_dir}")
    missing = _check_recordings()
    if missing:
        _print("Umieść nagrania prowadzącego w data/samples/ (poza repo) i uruchom ponownie.")
        return 1

    if args.force:
        _print("--force: czyszczę magazyn bezpieczeństwa demo (konta, mapowania).")
        _wipe_security_dir()
    _ensure_dirs()

    creds = None if args.force else load_credentials()
    created_fresh = False
    if creds is None:
        if not args.force and any(
            user_exists(layout.security_dir, login) for login, _ in DEMO_USERS
        ):
            _print(
                "Konta demo istnieją, ale brak pliku poświadczeń. "
                "Uruchom z --force, żeby utworzyć nowe hasła (stare nie da się odzyskać)."
            )
            return 1
        creds = _new_credentials()
        created_fresh = True

    apply_demo_env(creds)
    creds = _create_accounts(creds, force=args.force or created_fresh)
    save_credentials(creds)
    write_set_env_ps1(creds)

    video2 = find_demo_recordings()["video2"]
    if video2 is not None:
        _make_live_clip(video2, force=args.force)

    doctor_code = _run_doctor()
    _print_start()
    if doctor_code != 0:
        _print("doctor zgłosił BRAK — popraw środowisko przed pokazem.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
