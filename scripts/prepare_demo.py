#!/usr/bin/env python3
"""Przygotowanie pokazu: konta demo, nagrania, doctor, komendy startu serwera.

    python scripts/prepare_demo.py
    python scripts/prepare_demo.py --force

Tworzy użytkowników ``editor`` i ``authorized`` w katalogu demo. Hasła i URI ``otpauth://``
wypisuje raz. Ponowne uruchomienie nie nadpisuje istniejących kont (chyba że ``--force``).
Poświadczenia zostają w ``data/demo-security/demo_credentials.json`` (poza repo), żeby
``precompute_demo.py`` mógł zalogować się w nocy.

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
    CREDS_FILE,
    DEMO_DATA_DIR,
    DEMO_LIVE_DIR,
    DEMO_SECURITY_DIR,
    DEMO_USERS,
    HOST,
    PORT,
    PROFILE,
    ROOT,
    apply_demo_env,
    find_demo_recordings,
    live_clip_path,
    load_credentials,
    otpauth_uri,
    powershell_env_lines,
    random_secret,
    save_credentials,
    user_exists,
)

PASSWORD_LEN = 16
PASSPHRASE_LEN = 20


def _print(msg: str) -> None:
    print(msg, flush=True)


def _ensure_dirs() -> None:
    DEMO_DATA_DIR.mkdir(parents=True, exist_ok=True)
    DEMO_SECURITY_DIR.mkdir(parents=True, exist_ok=True)
    DEMO_LIVE_DIR.mkdir(parents=True, exist_ok=True)
    (DEMO_DATA_DIR / "logs").mkdir(parents=True, exist_ok=True)


def _wipe_security_dir() -> None:
    if DEMO_SECURITY_DIR.exists():
        shutil.rmtree(DEMO_SECURITY_DIR)
    DEMO_SECURITY_DIR.mkdir(parents=True, exist_ok=True)


def _new_credentials() -> dict[str, Any]:
    users: dict[str, dict[str, str]] = {}
    for login, role in DEMO_USERS:
        users[login] = {
            "role": role,
            "password": random_secret(PASSWORD_LEN),
            "totp_secret": "",
        }
    return {"master_passphrase": random_secret(PASSPHRASE_LEN), "users": users}


def _create_accounts(creds: dict[str, Any], *, force: bool) -> tuple[dict[str, Any], bool]:
    """Tworzy brakujące konta. Zwraca (poświadczenia, czy wypisano sekrety)."""
    sys.path.insert(0, str(ROOT / "src"))
    import security

    apply_demo_env(creds)
    security.configure()
    printed = False
    try:
        for login, role in DEMO_USERS:
            exists = user_exists(DEMO_SECURITY_DIR, login)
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
            printed = True
            _print(f"Konto '{login}' ({role}) utworzone.")
            _print(
                f"  Hasło (zapisz, nie będzie ponownie wypisane bez --force): {entry['password']}"
            )
            _print(f"  Sekret TOTP: {secret}")
            _print("  URI do aplikacji uwierzytelniającej:")
            _print(f"  {otpauth_uri(login, secret)}")
    finally:
        security.reset()
    return creds, printed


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
    result = subprocess.run(cmd, cwd=ROOT, check=False, timeout=120)  # noqa: S603
    if result.returncode == 0 and dest.is_file():
        _print(f"Klip na żywo (10 s, poza repo): {dest}")
    else:
        _print("UWAGA: nie udało się wyciąć klipu 10 s (ffmpeg). Komenda w docs/demo.md.")


def _run_doctor() -> int:
    env = os.environ.copy()
    env.update(
        {
            "APP_PROFILE": PROFILE,
            "ANON_DATA_DIR": str(DEMO_DATA_DIR),
            "ANON_SECURITY_DIR": str(DEMO_SECURITY_DIR),
        }
    )
    _print("\n--- scripts/doctor.py ---")
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "scripts" / "doctor.py"), "--profile", PROFILE],
        cwd=ROOT,
        env=env,
        check=False,
    )
    return int(result.returncode)


def _print_start(creds: dict[str, Any], *, secrets_printed: bool) -> None:
    _print("\nUstaw w tej sesji PowerShell:")
    for line in powershell_env_lines(creds):
        _print(f"  {line}")
    _print("\nUruchomienie serwera:")
    _print("  python scripts/run_server.py --no-prompt")
    _print(f"GUI: http://{HOST}:{PORT}/")
    _print(f"Katalog zadań demo: {DEMO_DATA_DIR}")
    _print(f"Magazyn kont demo: {DEMO_SECURITY_DIR}")
    if not secrets_printed:
        _print(
            f"Hasła i sekrety 2FA są w pliku lokalnym {CREDS_FILE} "
            "(poza repo). Nie commituj go i nie wklejaj do STATUS.md."
        )
    _print(
        "Wynik zapasowy na noc: python scripts/precompute_demo.py"
        "   Przed pokazem: python scripts/demo_check.py"
    )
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
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    _print(f"prepare_demo: profil {PROFILE}, katalog {ROOT}")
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
        if not args.force and any(user_exists(DEMO_SECURITY_DIR, login) for login, _ in DEMO_USERS):
            _print(
                "Konta demo istnieją, ale brak pliku poświadczeń. "
                "Uruchom z --force, żeby utworzyć nowe hasła (stare nie da się odzyskać)."
            )
            return 1
        creds = _new_credentials()
        created_fresh = True

    apply_demo_env(creds)
    creds, printed = _create_accounts(creds, force=args.force or created_fresh)
    save_credentials(creds)

    video2 = find_demo_recordings()["video2"]
    if video2 is not None:
        _make_live_clip(video2, force=args.force)

    doctor_code = _run_doctor()
    _print_start(creds, secrets_printed=printed)
    if doctor_code != 0:
        _print("doctor zgłosił BRAK — popraw środowisko przed pokazem.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
