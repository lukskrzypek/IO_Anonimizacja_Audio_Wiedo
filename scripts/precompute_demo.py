#!/usr/bin/env python3
"""Wynik zapasowy pokazu: oba nagrania przez prawdziwe API i worker, na noc.

    python scripts/precompute_demo.py
    python scripts/precompute_demo.py --fresh

Wysyła ``video1`` i ``video2`` (język ``en``, zakres ``face,txt,audio``), czeka na status
``review`` i zapisuje identyfikatory w ``data/demo-runtime/demo_jobs.json``. Log postępu:
``data/demo-runtime/logs/precompute.log``. Po przerwaniu wznawia: zadanie w ``review``
pomija, ``queued``/``running`` doczekuje, ``error`` wysyła ponownie.

``--fresh`` ignoruje wcześniejsze zadania zapasowe i wysyła nagrania od zera.

Wymaga wcześniejszego ``python scripts/prepare_demo.py``. Jeśli serwer demo nie działa,
skrypt startuje ``run_server.py`` i zatrzymuje go na końcu. Zadania zostają na dysku.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import pyotp
from demo_common import (
    BACKUP_LANGUAGE,
    BACKUP_RETENTION_DAYS,
    BACKUP_SCOPE,
    DEMO_DATA_DIR,
    HOST,
    JOBS_INDEX,
    PORT,
    PRECOMPUTE_LOG,
    ROOT,
    VIDEO_STEMS,
    apply_demo_env,
    find_demo_recordings,
    list_disk_jobs,
    load_credentials,
    load_jobs_index,
    port_is_free,
    resume_action,
    save_jobs_index,
)

POLL_SECONDS = 5.0
JOB_TIMEOUT_S = 4 * 3600  # video2 na CPU ~77 min; zapas na kolejkę i restart
SERVER_READY_S = 40.0


def _log(message: str) -> None:
    PRECOMPUTE_LOG.parent.mkdir(parents=True, exist_ok=True)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {message}"
    print(line, flush=True)
    with PRECOMPUTE_LOG.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _base() -> str:
    return f"http://{HOST}:{PORT}"


def _server_up() -> bool:
    try:
        response = httpx.get(_base() + "/", timeout=1.5)
    except httpx.HTTPError:
        return False
    return response.status_code == 200


def _wait_ready(proc: subprocess.Popen[str] | None) -> bool:
    deadline = time.time() + SERVER_READY_S
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        if _server_up():
            return True
        time.sleep(0.4)
    return False


def _start_server(creds: dict[str, Any]) -> subprocess.Popen[str] | None:
    if _server_up():
        _log("Serwer już działa — korzystam z niego.")
        return None
    if not port_is_free():
        raise RuntimeError(
            f"Port {PORT} jest zajęty, a HTTP na {_base()}/ nie odpowiada. "
            "Zatrzymaj proces albo zmień port."
        )
    env = os.environ.copy()
    apply_demo_env(creds)
    env.update({key: os.environ[key] for key in os.environ if key.startswith("ANON_")})
    env["APP_PROFILE"] = os.environ.get("APP_PROFILE", "dev")
    env["PYTHONIOENCODING"] = "utf-8"
    _log("Startuję serwer demo (run_server.py --no-prompt).")
    proc = subprocess.Popen(  # noqa: S603
        [
            sys.executable,
            str(ROOT / "scripts" / "run_server.py"),
            "--no-prompt",
            "--host",
            HOST,
            "--port",
            str(PORT),
        ],
        cwd=ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
    )
    if not _wait_ready(proc):
        err = ""
        if proc.stderr is not None:
            err = proc.stderr.read()[-400:]
        proc.kill()
        raise RuntimeError(f"Serwer demo nie wstał. {err}".strip())
    _log("Serwer demo gotowy.")
    return proc


def _totp(secret: str) -> str:
    return pyotp.TOTP(secret).now()


def _fresh_code(secret: str, used: str) -> str:
    totp = pyotp.TOTP(secret)
    deadline = time.time() + 40
    while time.time() < deadline:
        code = totp.now()
        if code != used:
            return code
        time.sleep(1)
    raise TimeoutError("nie pojawił się nowy kod TOTP")


def _login(client: httpx.Client, creds: dict[str, Any]) -> str:
    editor = creds["users"]["editor"]
    code = _totp(str(editor["totp_secret"]))
    response = client.post(
        "/auth/login",
        json={
            "login": "editor",
            "password": editor["password"],
            "totp_code": code,
        },
    )
    if response.status_code != 200:
        # Kod mógł zostać zużyty przy poprzedniej próbie w tym samym oknie.
        code = _fresh_code(str(editor["totp_secret"]), code)
        response = client.post(
            "/auth/login",
            json={
                "login": "editor",
                "password": editor["password"],
                "totp_code": code,
            },
        )
    if response.status_code != 200:
        raise RuntimeError(f"Logowanie editor nie powiodło się (HTTP {response.status_code}).")
    token = str(response.json().get("token", ""))
    if not token:
        raise RuntimeError("Logowanie nie zwróciło tokenu sesji.")
    return token


def _job_status(client: httpx.Client, token: str, job_id: str) -> dict[str, Any] | None:
    response = client.get(f"/jobs/{job_id}", headers={"Authorization": f"Bearer {token}"})
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        return None
    data = response.json()
    return data if isinstance(data, dict) else None


def _disk_status(job_id: str) -> str | None:
    for item in list_disk_jobs():
        if item["job_id"] == job_id:
            return str(item["status"])
    return None


def _upload(client: httpx.Client, token: str, path: Path) -> str:
    config = {
        "scope": BACKUP_SCOPE,
        "retention_days": BACKUP_RETENTION_DAYS,
        "voice_mode": "mute",
        "language": BACKUP_LANGUAGE,
    }
    mime = "video/mp4" if path.suffix.lower() == ".mp4" else "application/octet-stream"
    with path.open("rb") as handle:
        response = client.post(
            "/jobs",
            headers={"Authorization": f"Bearer {token}"},
            files={"file": (path.name, handle, mime)},
            data={"config": json.dumps(config)},
            timeout=300.0,
        )
    if response.status_code != 200:
        raise RuntimeError(f"Upload {path.name} nie powiódł się (HTTP {response.status_code}).")
    job_id = str(response.json().get("job_id", ""))
    if not job_id.startswith("job_"):
        raise RuntimeError(f"Upload {path.name} nie zwrócił job_id.")
    return job_id


def _wait_review(client: httpx.Client, token: str, job_id: str, label: str) -> str:
    deadline = time.time() + JOB_TIMEOUT_S
    last = ""
    while time.time() < deadline:
        data = _job_status(client, token, job_id)
        if data is None:
            disk = _disk_status(job_id)
            status = disk or "missing"
            progress = 0
        else:
            status = str(data.get("status", ""))
            progress = int(data.get("progress", 0) or 0)
        stamp = f"{label} {job_id} status={status} progress={progress}"
        if stamp != last:
            _log(stamp)
            last = stamp
        if status == "review":
            return status
        if status in {"error", "missing"}:
            return status
        time.sleep(POLL_SECONDS)
    _log(f"{label} {job_id} przekroczono limit czasu {JOB_TIMEOUT_S} s")
    return "timeout"


def _resolve_existing(
    client: httpx.Client, token: str, stem: str, index: dict[str, Any], *, fresh: bool
) -> tuple[str, str | None]:
    """Zwraca (akcja, job_id)."""
    if fresh:
        return "upload", None
    entry = index.get("jobs", {}).get(stem)
    job_id = str(entry.get("job_id", "")) if isinstance(entry, dict) else ""
    if not job_id:
        # Szukaj na dysku po nazwie pliku (wznowienie bez indeksu).
        source = find_demo_recordings()[stem]
        wanted = source.name if source is not None else f"{stem}.mp4"
        for item in list_disk_jobs():
            if item["display_name"] == wanted and item["status"] in {
                "review",
                "queued",
                "running",
                "published",
            }:
                job_id = str(item["job_id"])
                break
    if not job_id:
        return "upload", None
    data = _job_status(client, token, job_id)
    status = str(data.get("status")) if data is not None else _disk_status(job_id)
    return resume_action(status), job_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="pomiń zadania zapasowe i wyślij oba nagrania od zera",
    )
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    creds = load_credentials()
    if creds is None:
        print("Brak poświadczeń demo. Najpierw: python scripts/prepare_demo.py", file=sys.stderr)
        return 1
    recordings = find_demo_recordings()
    missing = [stem for stem, path in recordings.items() if path is None]
    if missing:
        print("Brak nagrań: " + ", ".join(f"data/samples/{s}.*" for s in missing), file=sys.stderr)
        return 1

    apply_demo_env(creds)
    DEMO_DATA_DIR.mkdir(parents=True, exist_ok=True)
    _log("precompute_demo start" + (" --fresh" if args.fresh else ""))

    proc: subprocess.Popen[str] | None = None
    started_here = False
    try:
        proc = _start_server(creds)
        started_here = proc is not None
        index = {"jobs": {}} if args.fresh else load_jobs_index()
        with httpx.Client(base_url=_base(), timeout=60.0) as client:
            token = _login(client, creds)
            _log("Zalogowano jako editor.")
            for stem in VIDEO_STEMS:
                source = recordings[stem]
                assert source is not None
                action, job_id = _resolve_existing(client, token, stem, index, fresh=args.fresh)
                if action == "skip" and job_id:
                    _log(f"{stem}: zadanie {job_id} już w stanie review/published — pomijam.")
                    index.setdefault("jobs", {})[stem] = {
                        "job_id": job_id,
                        "file": source.name,
                        "status": "review",
                    }
                    save_jobs_index(index)
                    continue
                if action == "wait" and job_id:
                    _log(f"{stem}: wznawiam oczekiwanie na {job_id}.")
                else:
                    job_id = _upload(client, token, source)
                    _log(f"{stem}: wysłano {source.name} jako {job_id}.")
                index.setdefault("jobs", {})[stem] = {
                    "job_id": job_id,
                    "file": source.name,
                    "status": "queued",
                }
                save_jobs_index(index)
                result = _wait_review(client, token, str(job_id), stem)
                index["jobs"][stem]["status"] = result
                save_jobs_index(index)
                if result != "review":
                    _log(f"{stem}: zakończone stanem {result}, nie review.")
                    return 1
                _log(f"{stem}: gotowe do przeglądu ({job_id}).")
        _log(f"Wszystkie zadania zapasowe są w review. Indeks: {JOBS_INDEX}")
        return 0
    except (RuntimeError, TimeoutError, httpx.HTTPError, OSError) as exc:
        _log(f"Błąd: {exc}")
        return 1
    finally:
        if started_here and proc is not None:
            _log("Zatrzymuję serwer uruchomiony przez precompute.")
            proc.terminate()
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
