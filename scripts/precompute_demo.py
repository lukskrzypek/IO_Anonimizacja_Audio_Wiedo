#!/usr/bin/env python3
"""Wynik zapasowy pokazu: nagrania przez prawdziwe API i worker, na noc.

    python scripts/precompute_demo.py
    python scripts/precompute_demo.py --fresh
    python scripts/precompute_demo.py --input clip.mp4 --data-dir data/demo-test --dry-run

Bez ``--input`` wysyła ``video1`` i ``video2`` (język ``en``, zakres ``face,txt,audio``).
``--input`` (powtarzalny) zastępuje tę listę; nazwa zadania pochodzi z nazwy pliku.
Czeka na status ``review`` i zapisuje identyfikatory w ``<korzeń>/demo_jobs.json``.
Log postępu: ``<korzeń>/logs/precompute.log``. Po przerwaniu wznawia: zadanie w ``review``
pomija, ``queued``/``running`` doczekuje, ``error`` wysyła ponownie.

``--fresh`` ignoruje wcześniejsze zadania zapasowe i wysyła nagrania od zera.
``--dry-run`` wypisuje plan (pliki, log, ścieżka pliku z hasłem, git check-ignore) i nic nie wysyła.
``--data-dir`` wskazuje KORZEŃ (domyślnie ``data/demo-runtime/``): ``jobs/``, ``security/``,
``logs/``, ``live/``. Inny korzeń izoluje też konta i plik haseł.

Wymaga wcześniejszego ``python scripts/prepare_demo.py`` (z tym samym ``--data-dir``).
Jeśli serwer demo nie działa, skrypt startuje ``run_server.py`` i zatrzymuje go na końcu.
Zadania zostają na dysku. Hasło główne i sekrety 2FA nie są wypisywane.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pyotp
from demo_common import (
    BACKUP_LANGUAGE,
    BACKUP_RETENTION_DAYS,
    BACKUP_SCOPE,
    HOST,
    PORT,
    ROOT,
    activate_layout,
    apply_demo_env,
    current_layout,
    find_demo_recordings,
    git_check_ignore,
    layout_from_data_dir,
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
    log_path = current_layout().precompute_log
    log_path.parent.mkdir(parents=True, exist_ok=True)
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {message}"
    print(line, flush=True)
    with log_path.open("a", encoding="utf-8", newline="\n") as handle:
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


STDERR_TAIL_CHARS = 400


def _server_failure_message(proc: subprocess.Popen[str]) -> str:
    """Czytelny komunikat z końcówką stderr (bez tracebacku kodeka)."""
    err = ""
    if proc.stderr is not None:
        try:
            err = proc.stderr.read()
        except (OSError, ValueError, UnicodeError):
            err = ""
    err = err.strip()[-STDERR_TAIL_CHARS:].strip()
    message = "Serwer demo nie wstał."
    if err:
        message += f" Ostatnie linie stderr:\n{err}"
    return message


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
    env["PYTHONUTF8"] = "1"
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
        encoding="utf-8",
        errors="replace",
    )
    if not _wait_ready(proc):
        proc.kill()  # najpierw zabij: read() na żywym procesie blokowałby bez końca
        raise RuntimeError(_server_failure_message(proc))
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


def _resolve_input_path(raw: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        cwd_candidate = (Path.cwd() / path).resolve()
        root_candidate = (ROOT / path).resolve()
        if cwd_candidate.is_file():
            return cwd_candidate
        if root_candidate.is_file():
            return root_candidate
        return cwd_candidate
    return path.resolve()


def resolve_jobs(inputs: list[str] | None) -> tuple[list[tuple[str, Path]], str | None]:
    """Lista (nazwa zadania, plik). Nazwa = stem pliku. Błąd jako drugi element."""
    if not inputs:
        recordings = find_demo_recordings()
        missing = [stem for stem, path in recordings.items() if path is None]
        if missing:
            return [], "Brak nagrań: " + ", ".join(f"data/samples/{s}.*" for s in missing)
        jobs: list[tuple[str, Path]] = []
        for stem, path in recordings.items():
            assert path is not None
            jobs.append((stem, path))
        return jobs, None

    jobs = []
    seen: set[str] = set()
    for raw in inputs:
        path = _resolve_input_path(raw)
        if not path.is_file():
            return [], f"Brak pliku wejściowego: {raw}"
        if path.suffix.lower() not in {".mp4", ".mov", ".mp3"}:
            return [], f"Nieobsługiwane rozszerzenie: {path.name}"
        stem = path.stem
        if not stem:
            return [], f"Nie można ustalić nazwy zadania z pliku: {path.name}"
        if stem in seen:
            return [], f"Powtórzona nazwa zadania '{stem}' (dwa pliki o tym samym rdzeniu)."
        seen.add(stem)
        jobs.append((stem, path))
    return jobs, None


def _resolve_existing(
    client: httpx.Client,
    token: str,
    stem: str,
    source: Path,
    index: dict[str, Any],
    *,
    fresh: bool,
) -> tuple[str, str | None]:
    """Zwraca (akcja, job_id)."""
    if fresh:
        return "upload", None
    entry = index.get("jobs", {}).get(stem)
    job_id = str(entry.get("job_id", "")) if isinstance(entry, dict) else ""
    if not job_id:
        # Szukaj na dysku po nazwie pliku (wznowienie bez indeksu).
        wanted = source.name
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


def _print_dry_run(jobs: list[tuple[str, Path]]) -> None:
    layout = current_layout()
    print("dry-run: nic nie zostanie wysłane i serwer nie wystartuje.")
    print("Do wysłania:")
    for stem, path in jobs:
        print(f"  zadanie '{stem}': {path}")
    print(f"Log: {layout.precompute_log}")
    print(f"Plik z hasłem głównym: {layout.creds_file}")
    ignored = git_check_ignore(layout.creds_file)
    if ignored is True:
        print("git check-ignore: plik z hasłem jest ignorowany przez git.")
    elif ignored is False:
        print("git check-ignore: plik z hasłem NIE jest ignorowany przez git.")
    else:
        print("git check-ignore: nie udało się sprawdzić (git niedostępny albo błąd).")
    print(f"Korzeń: {layout.root}")
    print(f"Katalog danych: {layout.data_dir}")
    print(f"Katalog kont: {layout.security_dir}")


def main(
    argv: list[str] | None = None,
    *,
    client_factory: Callable[[], Any] | None = None,
    start_server_fn: Callable[[dict[str, Any]], subprocess.Popen[str] | None] | None = None,
) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="pomiń zadania zapasowe i wyślij nagrania od zera",
    )
    parser.add_argument(
        "--input",
        action="append",
        default=None,
        metavar="PLIK",
        help="plik do wysłania (powtarzalny); bez tej opcji: video1 i video2",
    )
    parser.add_argument(
        "--data-dir",
        default="data/demo-runtime",
        help="korzeń pokazu/próby (jobs/, security/, logs/, live/; domyślnie data/demo-runtime)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="wypisz plan bez wysyłania i bez startu serwera",
    )
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")

    previous = activate_layout(layout_from_data_dir(args.data_dir))
    try:
        return _main_with_layout(
            args,
            client_factory=client_factory,
            start_server_fn=start_server_fn,
        )
    finally:
        activate_layout(previous)


def _main_with_layout(
    args: argparse.Namespace,
    *,
    client_factory: Callable[[], Any] | None,
    start_server_fn: Callable[[dict[str, Any]], subprocess.Popen[str] | None] | None,
) -> int:
    layout = current_layout()
    jobs, error = resolve_jobs(args.input)
    if error:
        print(error, file=sys.stderr)
        return 1

    if args.dry_run:
        _print_dry_run(jobs)
        return 0

    creds = load_credentials()
    if creds is None:
        hint = "python scripts/prepare_demo.py"
        if layout.isolated:
            hint += f" --data-dir {layout.root}"
        print(f"Brak poświadczeń demo. Najpierw: {hint}", file=sys.stderr)
        return 1

    apply_demo_env(creds)
    layout.data_dir.mkdir(parents=True, exist_ok=True)
    _log("precompute_demo start" + (" --fresh" if args.fresh else ""))

    proc: subprocess.Popen[str] | None = None
    started_here = False
    start_fn = start_server_fn if start_server_fn is not None else _start_server
    try:
        proc = start_fn(creds)
        started_here = proc is not None
        index = {"jobs": {}} if args.fresh else load_jobs_index()
        client_cm = (
            client_factory()
            if client_factory is not None
            else httpx.Client(base_url=_base(), timeout=60.0)
        )
        with client_cm as client:
            token = _login(client, creds)
            _log("Zalogowano jako editor.")
            for stem, source in jobs:
                action, job_id = _resolve_existing(
                    client, token, stem, source, index, fresh=args.fresh
                )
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
        _log(f"Wszystkie zadania zapasowe są w review. Indeks: {layout.jobs_index}")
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
