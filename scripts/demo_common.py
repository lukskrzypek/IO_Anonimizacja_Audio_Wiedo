"""Wspólne ścieżki i pomocniki skryptów demo (prepare / precompute / check).

Katalogi demo są poza zwykłym ``data/runtime`` i ``storage``, żeby pokaz nie mieszał się
z innymi zadaniami. Hasła i sekrety 2FA leżą wyłącznie w pliku lokalnym poza repo.
"""

from __future__ import annotations

import json
import os
import secrets
import socket
import sqlite3
import string
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "data" / "samples"
DEMO_ROOT = ROOT / "data" / "demo-runtime"
LIVE_CLIP_NAME = "live_10s.mp4"

HOST = "127.0.0.1"
PORT = 8000
PROFILE = "dev"
ISSUER = "ReportersWatch"
DEMO_USERS: tuple[tuple[str, str], ...] = (("editor", "editor"), ("authorized", "authorized"))
BACKUP_SCOPE = ["face", "txt", "audio"]
BACKUP_LANGUAGE = "en"
BACKUP_RETENTION_DAYS = 14
VIDEO_STEMS = ("video1", "video2")
MEDIA_EXTS = {".mp4", ".mov", ".mp3"}
PASSWORD_LEN = 16
PASSPHRASE_LEN = 20
MIN_FREE_BYTES_DEMO = 5 * 1024**3  # dwa nagrania + wyniki + zapas
CLOCK_SKEW_BRAK_S = 20.0
CLOCK_SKEW_UWAGA_S = 5.0

WINDOWS_SECRET_PERM_NOTE = (
    "Windows: chmod 0600 nie ogranicza ACL (liczy się tylko flaga tylko-do-odczytu). "
    "Ochronę dają uprawnienia NTFS profilu użytkownika. Trzymaj katalog demo w profilu, "
    "nie nadawaj dostępu innym kontom i nie wysyłaj plików z hasłem poza ten komputer."
)


@dataclass(frozen=True)
class DemoLayout:
    """Ścieżki jednego korzenia pokazu albo próby.

    ``<korzeń>/jobs`` = ANON_DATA_DIR i ``<korzeń>/security`` = ANON_SECURITY_DIR (rodzeństwo,
    nigdy jedno w drugim); obok ``logs``, ``live``, ``set_env.ps1``, ``demo_jobs.json``.
    """

    root: Path
    data_dir: Path
    security_dir: Path
    live_dir: Path
    creds_file: Path
    jobs_index: Path
    precompute_log: Path
    set_env_ps1: Path
    isolated: bool


_ACTIVE_LAYOUT: DemoLayout | None = None


def build_layout(root: Path) -> DemoLayout:
    security_dir = root / "security"
    return DemoLayout(
        root=root,
        data_dir=root / "jobs",
        security_dir=security_dir,
        live_dir=root / "live",
        creds_file=security_dir / "demo_credentials.json",
        jobs_index=root / "demo_jobs.json",
        precompute_log=root / "logs" / "precompute.log",
        set_env_ps1=root / "set_env.ps1",
        isolated=root != DEMO_ROOT.resolve(),
    )


def default_demo_layout() -> DemoLayout:
    return build_layout(DEMO_ROOT.resolve())


def resolve_data_dir(value: str | Path | None) -> Path:
    """Korzeń z ``--data-dir`` względem korzenia repo, gdy nie jest bezwzględny."""
    if value is None or str(value).strip() == "":
        return DEMO_ROOT.resolve()
    path = Path(value)
    if not path.is_absolute():
        path = ROOT / path
    return path.resolve()


def layout_from_data_dir(value: str | Path | None) -> DemoLayout:
    """Domyślny pokaz albo izolowana próba w podanym korzeniu."""
    return build_layout(resolve_data_dir(value))


def current_layout() -> DemoLayout:
    return _ACTIVE_LAYOUT if _ACTIVE_LAYOUT is not None else default_demo_layout()


def activate_layout(layout: DemoLayout) -> DemoLayout:
    """Ustawia aktywny układ ścieżek. Zwraca poprzedni (do przywrócenia w testach)."""
    global _ACTIVE_LAYOUT
    previous = current_layout()
    _ACTIVE_LAYOUT = layout
    return previous


def write_text_lf(path: Path, text: str) -> None:
    """Zapis UTF-8 bez BOM, końce linii LF."""
    path.parent.mkdir(parents=True, exist_ok=True)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    path.write_bytes(normalized.encode("utf-8"))


def restrict_secret_file(path: Path) -> None:
    """Ogranicza odczyt pliku tam, gdzie system honoruje tryb POSIX."""
    try:
        path.chmod(0o600)
    except OSError:
        pass


def restrict_secret_dir(path: Path) -> None:
    try:
        path.chmod(0o700)
    except OSError:
        pass


def secret_perm_note() -> str:
    if os.name == "nt":
        return WINDOWS_SECRET_PERM_NOTE
    return "Plik z hasłem i sekretami ma uprawnienia 0600 (odczyt tylko dla właściciela)."


def git_check_ignore(path: Path) -> bool | None:
    """True = ignorowany, False = nieignorowany, None = git niedostępny albo błąd."""
    try:
        result = subprocess.run(  # noqa: S603
            ["git", "check-ignore", "-q", "--", str(path)],
            cwd=ROOT,
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        return None
    if result.returncode == 0:
        return True
    if result.returncode == 1:
        return False
    return None


def demo_env(creds: dict[str, Any] | None = None) -> dict[str, str]:
    """Zmienne sesji demo. Hasło główne tylko gdy podano poświadczenia."""
    layout = current_layout()
    env = {
        "APP_PROFILE": PROFILE,
        "ANON_DATA_DIR": str(layout.data_dir),
        "ANON_SECURITY_DIR": str(layout.security_dir),
    }
    if creds is not None:
        env["ANON_MASTER_PASSPHRASE"] = str(creds["master_passphrase"])
    return env


def apply_demo_env(creds: dict[str, Any] | None = None) -> None:
    for key, value in demo_env(creds).items():
        os.environ[key] = value


def powershell_env_lines() -> list[str]:
    """Linie PowerShell bez hasła głównego (hasło nie trafia do konsoli)."""
    layout = current_layout()
    return [
        f'$env:APP_PROFILE = "{PROFILE}"',
        f'$env:ANON_DATA_DIR = "{layout.data_dir}"',
        f'$env:ANON_SECURITY_DIR = "{layout.security_dir}"',
    ]


def passphrase_console_hint() -> str:
    layout = current_layout()
    return (
        "Hasło główne nie jest wypisywane. Na prawdziwych danych uruchom "
        "`python scripts/run_server.py` (bez --no-prompt) i wpisz hasło z pliku "
        f"{layout.creds_file}."
    )


def write_set_env_ps1(creds: dict[str, Any], path: Path | None = None) -> Path:
    """Zapisuje zmienne sesji, w tym hasło główne, do pliku poza repo."""
    layout = current_layout()
    target = path if path is not None else layout.set_env_ps1
    passphrase = str(creds["master_passphrase"]).replace("'", "''")
    lines = [
        "# Lokalne zmienne pokazu. Nie commituj i nie wysyłaj poza ten komputer.",
        f'$env:APP_PROFILE = "{PROFILE}"',
        f'$env:ANON_DATA_DIR = "{layout.data_dir}"',
        f'$env:ANON_SECURITY_DIR = "{layout.security_dir}"',
        "# Hasło główne tylko do automatyzacji (--no-prompt). Na pokazie użyj getpass.",
        f"$env:ANON_MASTER_PASSPHRASE = '{passphrase}'",
        "",
    ]
    write_text_lf(target, "\n".join(lines))
    restrict_secret_file(target)
    return target


def random_secret(length: int) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def otpauth_uri(login: str, secret: str) -> str:
    return f"otpauth://totp/{ISSUER}:{quote(login)}?secret={secret}&issuer={ISSUER}"


def find_recording(stem: str, samples_dir: Path | None = None) -> Path | None:
    """Pierwszy plik ``stem.*`` z rozszerzeniem MP4/MOV/MP3."""
    folder = samples_dir if samples_dir is not None else SAMPLES_DIR
    if not folder.is_dir():
        return None
    matches = sorted(
        path
        for path in folder.glob(f"{stem}.*")
        if path.is_file() and path.suffix.lower() in MEDIA_EXTS
    )
    return matches[0] if matches else None


def find_demo_recordings(samples_dir: Path | None = None) -> dict[str, Path | None]:
    return {stem: find_recording(stem, samples_dir) for stem in VIDEO_STEMS}


def live_clip_path() -> Path:
    return current_layout().live_dir / LIVE_CLIP_NAME


def load_credentials(path: Path | None = None) -> dict[str, Any] | None:
    target = path if path is not None else current_layout().creds_file
    if not target.is_file():
        return None
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if "master_passphrase" not in data or "users" not in data:
        return None
    users = data["users"]
    if not isinstance(users, dict):
        return None
    for login, _role in DEMO_USERS:
        entry = users.get(login)
        if not isinstance(entry, dict):
            return None
        if not entry.get("password") or not entry.get("totp_secret"):
            return None
    return data


def save_credentials(data: dict[str, Any], path: Path | None = None) -> Path:
    target = path if path is not None else current_layout().creds_file
    restrict_secret_dir(target.parent)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    write_text_lf(target, payload)
    restrict_secret_file(target)
    return target


def user_exists(security_dir: Path, login: str) -> bool:
    db_path = security_dir / "security.db"
    if not db_path.is_file():
        return False
    try:
        conn = sqlite3.connect(db_path)
        try:
            row = conn.execute("SELECT 1 FROM users WHERE login = ?", (login,)).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return row is not None


def list_disk_jobs(data_dir: Path | None = None) -> list[dict[str, Any]]:
    """Zadania z dysku: id, status, display_name. Bez treści detekcji."""
    root = (data_dir if data_dir is not None else current_layout().data_dir) / "jobs"
    if not root.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for path in sorted(root.iterdir()):
        if not path.is_dir() or not path.name.startswith("job_"):
            continue
        status = "error"
        progress = 0
        display_name = ""
        try:
            state = json.loads((path / "state.json").read_text(encoding="utf-8"))
            if isinstance(state, dict):
                status = str(state.get("status", "error"))
                progress = int(state.get("progress", 0) or 0)
        except (OSError, ValueError, TypeError):
            status = "error"
        try:
            meta = json.loads((path / "job.json").read_text(encoding="utf-8"))
            if isinstance(meta, dict):
                display_name = str(meta.get("display_name", ""))
        except (OSError, ValueError, TypeError):
            display_name = ""
        found.append(
            {
                "job_id": path.name,
                "status": status,
                "progress": progress,
                "display_name": display_name,
            }
        )
    return found


def load_jobs_index(path: Path | None = None) -> dict[str, Any]:
    target = path if path is not None else current_layout().jobs_index
    if not target.is_file():
        return {"jobs": {}}
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"jobs": {}}
    if not isinstance(data, dict):
        return {"jobs": {}}
    jobs = data.get("jobs")
    if not isinstance(jobs, dict):
        data["jobs"] = {}
    return data


def save_jobs_index(data: dict[str, Any], path: Path | None = None) -> None:
    target = path if path is not None else current_layout().jobs_index
    write_text_lf(target, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def resume_action(status: str | None) -> str:
    """Co zrobić z zapisanym zadaniem zapasowym: skip / wait / retry / upload."""
    if status is None:
        return "upload"
    if status == "review":
        return "skip"
    if status in {"queued", "running"}:
        return "wait"
    if status in {"published", "rejected"}:
        return "skip"
    return "retry"


def port_is_free(host: str = HOST, port: int = PORT) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def classify_clock_skew(skew_s: float | None) -> tuple[str, str]:
    """Zwraca (OK|UWAGA|BRAK, opis). ``None`` = nie udało się porównać z czasem wzorcowym."""
    if skew_s is None:
        return "UWAGA", "nie udało się porównać zegara z czasem sieciowym"
    abs_skew = abs(skew_s)
    detail = f"odchylenie {skew_s:+.1f} s względem czasu sieciowego"
    if abs_skew > CLOCK_SKEW_BRAK_S:
        return "BRAK", detail
    if abs_skew > CLOCK_SKEW_UWAGA_S:
        return "UWAGA", detail
    return "OK", detail
