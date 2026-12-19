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
from pathlib import Path
from typing import Any
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT / "data" / "samples"
DEMO_DATA_DIR = ROOT / "data" / "demo-runtime"
DEMO_SECURITY_DIR = ROOT / "data" / "demo-security"
DEMO_LIVE_DIR = ROOT / "data" / "demo-live"
CREDS_FILE = DEMO_SECURITY_DIR / "demo_credentials.json"
JOBS_INDEX = DEMO_DATA_DIR / "demo_jobs.json"
PRECOMPUTE_LOG = DEMO_DATA_DIR / "logs" / "precompute.log"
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


def demo_env(creds: dict[str, Any] | None = None) -> dict[str, str]:
    """Zmienne sesji demo. Hasło główne tylko gdy podano poświadczenia."""
    env = {
        "APP_PROFILE": PROFILE,
        "ANON_DATA_DIR": str(DEMO_DATA_DIR),
        "ANON_SECURITY_DIR": str(DEMO_SECURITY_DIR),
    }
    if creds is not None:
        env["ANON_MASTER_PASSPHRASE"] = str(creds["master_passphrase"])
    return env


def apply_demo_env(creds: dict[str, Any] | None = None) -> None:
    for key, value in demo_env(creds).items():
        os.environ[key] = value


def powershell_env_lines(creds: dict[str, Any] | None = None) -> list[str]:
    lines = [
        f'$env:APP_PROFILE = "{PROFILE}"',
        f'$env:ANON_DATA_DIR = "{DEMO_DATA_DIR}"',
        f'$env:ANON_SECURITY_DIR = "{DEMO_SECURITY_DIR}"',
    ]
    if creds is not None:
        lines.append(f'$env:ANON_MASTER_PASSPHRASE = "{creds["master_passphrase"]}"')
    return lines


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
    return DEMO_LIVE_DIR / LIVE_CLIP_NAME


def load_credentials(path: Path | None = None) -> dict[str, Any] | None:
    target = path if path is not None else CREDS_FILE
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
    target = path if path is not None else CREDS_FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    target.write_text(payload, encoding="utf-8")
    try:
        target.chmod(0o600)
    except OSError:
        pass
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
    root = (data_dir if data_dir is not None else DEMO_DATA_DIR) / "jobs"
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
    target = path if path is not None else JOBS_INDEX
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
    target = path if path is not None else JOBS_INDEX
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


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
