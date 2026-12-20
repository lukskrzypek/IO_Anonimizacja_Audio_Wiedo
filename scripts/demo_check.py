#!/usr/bin/env python3
"""Pre-flight przed pokazem: modele, ffmpeg, miejsce, konta, nagrania, port, zegar 2FA.

    python scripts/demo_check.py [--data-dir data/demo-test]

Każda pozycja to OK albo BRAK (albo UWAGA). Przy BRAK/UWAGA wypisywana jest komenda naprawy.
Kod wyjścia: 0 = nic krytycznego, 1 = jest co najmniej jeden BRAK.
"""

from __future__ import annotations

import argparse
import email.utils
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC

from demo_common import (
    DEMO_USERS,
    HOST,
    MIN_FREE_BYTES_DEMO,
    PORT,
    PROFILE,
    ROOT,
    VIDEO_STEMS,
    activate_layout,
    classify_clock_skew,
    current_layout,
    find_demo_recordings,
    layout_from_data_dir,
    list_disk_jobs,
    live_clip_path,
    load_credentials,
    load_jobs_index,
    port_is_free,
    user_exists,
)

OK, BRAK, UWAGA = "OK", "BRAK", "UWAGA"
TIME_URLS = (
    "https://www.google.com",
    "https://www.cloudflare.com",
)


@dataclass
class Check:
    status: str
    name: str
    detail: str = ""
    fix: str = ""


def _print_checks(checks: list[Check]) -> int:
    for item in checks:
        line = f"[{item.status:<5}] {item.name}"
        if item.detail:
            line = f"{line}: {item.detail}"
        print(line)
        if item.fix:
            print(f"        napraw: {item.fix}")
    broken = [c for c in checks if c.status == BRAK]
    warned = [c for c in checks if c.status == UWAGA]
    print(f"\nPodsumowanie: {len(broken)} BRAK, {len(warned)} UWAGA, {len(checks)} sprawdzeń.")
    return 1 if broken else 0


def check_ffmpeg() -> list[Check]:
    out: list[Check] = []
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        if path:
            out.append(Check(OK, tool, path))
        else:
            out.append(
                Check(
                    BRAK,
                    tool,
                    "nie ma na PATH",
                    "winget install Gyan.FFmpeg   # potem otwórz nowe okno PowerShell",
                )
            )
    return out


def _doctor_env() -> dict[str, str]:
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
    return env


def check_models() -> list[Check]:
    """Modele przez doctor.py (te same ścieżki i komunikaty naprawy)."""
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "scripts" / "doctor.py"), "--profile", PROFILE],
        cwd=ROOT,
        env=_doctor_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    out: list[Check] = []
    wanted = (
        "model twarzy",
        "model tekstu",
        "model tablic",
        "Whisper",
    )
    for raw in result.stdout.splitlines():
        line = raw.strip()
        if not line.startswith("["):
            continue
        status = line[1:6].strip()
        rest = line[7:] if len(line) > 7 else line
        name = rest.split(":", 1)[0].strip()
        if not any(token in name for token in wanted):
            continue
        detail = rest.split(":", 1)[1].strip() if ":" in rest else ""
        mapped = BRAK if status == BRAK else (UWAGA if status == UWAGA else OK)
        fix = ""
        if mapped != OK:
            if "ffmpeg" in name or "ffprobe" in name:
                fix = "winget install Gyan.FFmpeg   # potem otwórz nowe okno PowerShell"
            else:
                fix = f"python scripts/download_models.py --profile {PROFILE}"
        out.append(Check(mapped, name, detail, fix))
    if not out:
        out.append(
            Check(
                BRAK,
                "modele (doctor.py)",
                "brak wyniku doctora",
                f"python scripts/doctor.py --profile {PROFILE}",
            )
        )
    return out


def check_disk() -> list[Check]:
    root = current_layout().root
    probe = root if root.exists() else ROOT
    free = shutil.disk_usage(probe).free
    free_gb = free / 1024**3
    if free < MIN_FREE_BYTES_DEMO:
        return [
            Check(
                BRAK,
                "wolne miejsce",
                f"{free_gb:.1f} GB (wymagane ≥ 5 GB)",
                "zwolnij miejsce na dysku z repozytorium",
            )
        ]
    return [Check(OK, "wolne miejsce", f"{free_gb:.1f} GB")]


def check_accounts() -> list[Check]:
    out: list[Check] = []
    layout = current_layout()
    creds = load_credentials()
    if creds is None:
        out.append(
            Check(
                BRAK,
                "poświadczenia demo",
                f"brak {layout.creds_file}",
                "python scripts/prepare_demo.py",
            )
        )
    else:
        out.append(Check(OK, "poświadczenia demo", str(layout.creds_file)))
    if not layout.security_dir.is_dir():
        out.append(
            Check(
                BRAK,
                "magazyn kont demo",
                f"brak {layout.security_dir}",
                "python scripts/prepare_demo.py",
            )
        )
        return out
    for login, role in DEMO_USERS:
        if user_exists(layout.security_dir, login):
            out.append(Check(OK, f"konto {login}", role))
        else:
            out.append(
                Check(
                    BRAK,
                    f"konto {login}",
                    "brak w magazynie demo",
                    "python scripts/prepare_demo.py",
                )
            )
    return out


def check_recordings() -> list[Check]:
    out: list[Check] = []
    found = find_demo_recordings()
    for stem in VIDEO_STEMS:
        path = found[stem]
        if path is None:
            out.append(
                Check(
                    BRAK,
                    f"nagranie {stem}",
                    f"brak data/samples/{stem}.*",
                    f"skopiuj nagranie prowadzącego do data/samples/{stem}.mp4",
                )
            )
        else:
            out.append(Check(OK, f"nagranie {stem}", path.name))
    clip = live_clip_path()
    if clip.is_file() and clip.stat().st_size > 0:
        out.append(Check(OK, "klip na żywo 10 s", str(clip)))
    else:
        out.append(
            Check(
                UWAGA,
                "klip na żywo 10 s",
                f"brak {clip}",
                "python scripts/prepare_demo.py",
            )
        )
    return out


def check_port() -> list[Check]:
    if port_is_free(HOST, PORT):
        return [Check(OK, f"port {PORT}", f"{HOST}:{PORT} wolny")]
    return [
        Check(
            BRAK,
            f"port {PORT}",
            f"{HOST}:{PORT} zajęty",
            f"zatrzymaj proces na porcie {PORT} i uruchom ponownie demo_check",
        )
    ]


def _network_unix_time() -> float | None:
    for url in TIME_URLS:
        request = urllib.request.Request(url, method="HEAD")
        try:
            with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310
                header = response.headers.get("Date")
        except (urllib.error.URLError, TimeoutError, OSError):
            continue
        if not header:
            continue
        parsed = email.utils.parsedate_to_datetime(header)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.timestamp()
    return None


def check_clock() -> list[Check]:
    remote = _network_unix_time()
    skew = None if remote is None else (time.time() - remote)
    status, detail = classify_clock_skew(skew)
    fix = ""
    if status != OK:
        fix = (
            "zsynchronizuj zegar Windows (Ustawienia → Czas i język → Synchronizuj teraz) "
            "albo: w32tm /resync"
        )
    mapped = BRAK if status == BRAK else (UWAGA if status == UWAGA else OK)
    return [Check(mapped, "zegar systemowy (2FA)", detail, fix)]


def check_backup_jobs() -> list[Check]:
    index = load_jobs_index()
    jobs = index.get("jobs") if isinstance(index.get("jobs"), dict) else {}
    disk = {item["job_id"]: item for item in list_disk_jobs()}
    out: list[Check] = []
    for stem in VIDEO_STEMS:
        entry = jobs.get(stem) if isinstance(jobs, dict) else None
        job_id = str(entry.get("job_id", "")) if isinstance(entry, dict) else ""
        if not job_id or job_id not in disk:
            out.append(
                Check(
                    UWAGA,
                    f"zadanie zapasowe {stem}",
                    f"brak w {current_layout().root}",
                    "python scripts/precompute_demo.py   # na noc, ok. 1,5–2 h na CPU",
                )
            )
            continue
        status = str(disk[job_id]["status"])
        if status == "review":
            out.append(Check(OK, f"zadanie zapasowe {stem}", f"{job_id} review"))
        else:
            out.append(
                Check(
                    UWAGA,
                    f"zadanie zapasowe {stem}",
                    f"{job_id} status={status}",
                    "python scripts/precompute_demo.py",
                )
            )
    return out


def run_checks() -> list[Check]:
    checks: list[Check] = []
    checks += check_models()
    checks += check_ffmpeg()
    checks += check_disk()
    checks += check_accounts()
    checks += check_recordings()
    checks += check_port()
    checks += check_clock()
    checks += check_backup_jobs()
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--data-dir",
        default="data/demo-runtime",
        help="korzeń pokazu/próby (jobs/, security/, logs/, live/)",
    )
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    print(f"demo_check: profil {PROFILE}, GUI http://{HOST}:{PORT}/\n")
    previous = activate_layout(layout_from_data_dir(args.data_dir))
    try:
        return _print_checks(run_checks())
    finally:
        activate_layout(previous)


if __name__ == "__main__":
    raise SystemExit(main())
