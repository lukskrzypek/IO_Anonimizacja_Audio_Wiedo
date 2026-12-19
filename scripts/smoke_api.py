"""Dymny przebieg API na żywym uvicornie (katalog tymczasowy na konta i próbkę).

Zakłada redaktora i osobę uprawnioną, wgrywa próbkę 720p, zatwierdza zadanie
i sprawdza restore, zły token, zły plik, nagłówki oraz CSV.
Wypisuje PASS albo FAIL dla każdego kroku. Kod wyjścia 1, gdy cokolwiek nie przejdzie.

Uruchomienie z katalogu repozytorium (po ``pip install -e ".[dev,vision,audio,cpu]"``):

    python scripts/smoke_api.py
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pyotp

REPO = Path(__file__).resolve().parents[1]
PASSWORD = "HasloTest1"  # noqa: S105 — hasło tylko w procesie, nie jest logowane
CONFIG = json.dumps(
    {"scope": ["face"], "retention_days": 7, "voice_mode": "mute", "language": "pl"}
)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _step(results: list[tuple[str, bool]], name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok))
    line = f"{'PASS' if ok else 'FAIL'}  {name}"
    if detail:
        line = f"{line}  ({detail})"
    print(line, flush=True)


def _code(secret: str) -> str:
    return pyotp.TOTP(secret).now()


def _fresh_code(secret: str, used: str) -> str:
    """Kod z kolejnego okna TOTP (ten sam krok, co przy logowaniu, jest odrzucany)."""
    totp = pyotp.TOTP(secret)
    deadline = time.time() + 40
    while time.time() < deadline:
        code = totp.now()
        if code != used:
            return code
        time.sleep(1)
    raise TimeoutError("nie pojawił się nowy kod TOTP")


def _create_users(work: Path) -> tuple[str, str]:
    os.environ["ANON_SECURITY_DIR"] = str(work / "security")
    os.environ["ANON_MASTER_PASSPHRASE"] = "smoke-master-passphrase"
    os.environ["APP_PROFILE"] = "dev"
    sys.path.insert(0, str(REPO / "src"))
    import security

    security.configure()
    editor = security.create_user("editor", PASSWORD, "editor")
    authorized = security.create_user("authorized", PASSWORD, "authorized")
    security.reset()
    return editor, authorized


def _sample(work: Path) -> Path:
    sys.path.insert(0, str(REPO / "scripts"))
    from make_samples import make_samples

    paths = make_samples(work / "samples", duration_s=1.0, fps=10)
    match = next(path for path in paths if path.name.startswith("sample_720p"))
    return match


def _wait_ready(base: str, proc: subprocess.Popen[str]) -> bool:
    deadline = time.time() + 30
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        try:
            response = httpx.get(base + "/", timeout=1.0)
        except httpx.HTTPError:
            time.sleep(0.3)
            continue
        if response.status_code == 200:
            return True
    return False


def _login(client: httpx.Client, login: str, secret: str) -> tuple[int, str, str]:
    code = _code(secret)
    response = client.post(
        "/auth/login",
        json={"login": login, "password": PASSWORD, "totp_code": code},
    )
    token = ""
    if response.status_code == 200:
        token = str(response.json().get("token", ""))
    return response.status_code, token, code


def main() -> int:
    results: list[tuple[str, bool]] = []
    work = Path(tempfile.mkdtemp(prefix="anon-smoke-"))
    jobs_root = REPO / "data" / "jobs"
    before = set(jobs_root.glob("job_*")) if jobs_root.is_dir() else set()
    proc: subprocess.Popen[str] | None = None
    try:
        editor_secret, auth_secret = _create_users(work)
        _step(results, "konta editor i authorized", True)
        sample = _sample(work)
        _step(results, "próbka 720p", sample.is_file() and sample.stat().st_size > 0)

        port = _free_port()
        base = f"http://127.0.0.1:{port}"
        env = os.environ.copy()
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "api.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=REPO,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        ready = _wait_ready(base, proc)
        _step(results, "start API", ready, base if ready else "serwer nie wstał")
        if not ready:
            return 1

        with httpx.Client(base_url=base, timeout=60.0) as client:
            status, token, _used = _login(client, "editor", editor_secret)
            _step(results, "logowanie editora", status == 200 and bool(token), f"HTTP {status}")
            auth = {"Authorization": f"Bearer {token}"}

            with sample.open("rb") as handle:
                uploaded = client.post(
                    "/jobs",
                    headers=auth,
                    files={"file": (sample.name, handle, "video/mp4")},
                    data={"config": CONFIG},
                )
            job_id = uploaded.json().get("job_id", "") if uploaded.status_code == 200 else ""
            _step(
                results,
                "upload próbki 720p",
                uploaded.status_code == 200 and str(job_id).startswith("job_"),
                f"HTTP {uploaded.status_code}",
            )

            seen = ""
            deadline = time.time() + 25
            while time.time() < deadline and job_id:
                polled = client.get(f"/jobs/{job_id}", headers=auth)
                if polled.status_code == 200:
                    seen = str(polled.json().get("status", ""))
                    if seen == "review":
                        break
                time.sleep(1)
            _step(results, "status zadania review", seen == "review", seen or "brak")

            detections = client.get(f"/jobs/{job_id}/detections", headers=auth) if job_id else None
            det_ok = detections is not None and detections.status_code == 200
            det_ok = det_ok and isinstance(detections.json(), list) if detections else False
            _step(
                results,
                "pobranie detekcji",
                bool(det_ok),
                f"HTTP {detections.status_code}" if detections else "brak zadania",
            )

            approved = client.post(f"/jobs/{job_id}/approve", headers=auth) if job_id else None
            _step(
                results,
                "zatwierdzenie",
                approved is not None and approved.status_code == 200,
                f"HTTP {approved.status_code}" if approved else "brak zadania",
            )

            editor_restore = (
                client.post(
                    f"/jobs/{job_id}/restore",
                    headers=auth,
                    json={"totp_code": _code(editor_secret)},
                )
                if job_id
                else None
            )
            _step(
                results,
                "restore jako editor",
                editor_restore is not None and editor_restore.status_code == 403,
                f"HTTP {editor_restore.status_code}" if editor_restore else "brak zadania",
            )

            auth_status, auth_token, auth_used = _login(client, "authorized", auth_secret)
            _step(
                results,
                "logowanie authorized",
                auth_status == 200 and bool(auth_token),
                f"HTTP {auth_status}",
            )
            auth_headers = {"Authorization": f"Bearer {auth_token}"}
            bad = client.post(
                f"/jobs/{job_id}/restore",
                headers=auth_headers,
                json={"totp_code": "000000" if auth_used != "000000" else "111111"},
            )
            _step(
                results, "restore ze złym kodem", bad.status_code == 403, f"HTTP {bad.status_code}"
            )

            try:
                good_code = _fresh_code(auth_secret, auth_used)
            except TimeoutError as exc:
                good_code = ""
                _step(results, "restore z nowym kodem", False, str(exc))
            else:
                good = client.post(
                    f"/jobs/{job_id}/restore",
                    headers=auth_headers,
                    json={"totp_code": good_code},
                )
                # Od A3.3: zadanie bez zapisanych mapowań -> 409 restore_no_mapping.
                # TODO(A4.1): po integracji POST /jobs z run_pipeline ten krok ma
                # zwracać 200 i trzeba go wtedy zaktualizować.
                try:
                    body = good.json()
                except ValueError:
                    body = {}
                body_ok = (
                    isinstance(body, dict)
                    and body.get("code") == "restore_no_mapping"
                    and bool(body.get("message_pl"))
                )
                _step(
                    results,
                    "restore z nowym kodem",
                    good.status_code == 409 and body_ok,
                    f"HTTP {good.status_code}, ciało {'ok' if body_ok else 'złe'}",
                )

            bogus = client.get(
                "/jobs/job_0123456789ab",
                headers={"Authorization": "Bearer nie-ma-takiego-tokenu"},
            )
            _step(results, "zły token", bogus.status_code == 401, f"HTTP {bogus.status_code}")

            rejected = client.post(
                "/jobs",
                headers=auth,
                files={"file": ("zly.mp4", b"to nie jest film", "application/octet-stream")},
                data={"config": CONFIG},
            )
            body = (
                rejected.json()
                if rejected.headers.get("content-type", "").startswith("application/json")
                else {}
            )
            _step(
                results,
                "upload złego pliku",
                rejected.status_code == 422 and "message_pl" in body,
                f"HTTP {rejected.status_code}",
            )

            probed = client.get(f"/jobs/{job_id}", headers=auth) if job_id else client.get("/")
            headers = {key.lower(): value for key, value in probed.headers.items()}
            header_ok = (
                "default-src 'self'" in headers.get("content-security-policy", "")
                and headers.get("x-frame-options") == "DENY"
                and headers.get("x-content-type-options") == "nosniff"
                and headers.get("referrer-policy") == "no-referrer"
                and "no-store" in headers.get("cache-control", "")
            )
            _step(results, "nagłówki bezpieczeństwa", header_ok)

            report = client.get("/reports/global", headers=auth, params={"format": "csv"})
            csv_ok = (
                report.status_code == 200
                and "text/csv" in report.headers.get("content-type", "")
                and report.text.startswith("file,faces,plates,text,speech,anonymized_total\n")
            )
            _step(results, "raport CSV", csv_ok, f"HTTP {report.status_code}")
    except Exception as exc:  # ostatnia siatka: krok, którego nie zdążyliśmy oznaczyć
        _step(results, "przebieg dymny", False, type(exc).__name__)
        print(f"FAIL  wyjątek: {exc}", file=sys.stderr)
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        if jobs_root.is_dir():
            for path in jobs_root.glob("job_*"):
                if path not in before:
                    import shutil

                    shutil.rmtree(path, ignore_errors=True)

    failed = sum(1 for _name, ok in results if not ok)
    print(f"wynik: {len(results) - failed} PASS, {failed} FAIL")
    return 1 if failed or not results else 0


if __name__ == "__main__":
    raise SystemExit(main())
