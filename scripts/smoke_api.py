"""Dymny przebieg API na żywym uvicornie (katalog tymczasowy na konta i próbkę).

Startuje serwer przez ``scripts/run_server.py`` (hasło główne z ``ANON_MASTER_PASSPHRASE``),
zakłada redaktora i osobę uprawnioną, wgrywa 5-sekundowy klip, czeka aż prawdziwy worker
doprowadzi zadanie do ``review``, sprawdza listę, koryguje detekcje, sprawdza blokadę publikacji
przed renderem, renderuje, sprawdza podgląd, zatwierdza
i robi restore (200) z prawdziwymi mapowaniami, a także zły token, zły plik, nagłówki oraz CSV.
Serwer bez hasła ma się nie uruchomić.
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


CLIP_SOURCE = REPO / "data" / "samples" / "video1.mp4"


def _sample(work: Path) -> Path:
    """Pierwsze 5 s prawdziwego nagrania (są twarze); bez niego syntetyczna próbka 720p."""
    if CLIP_SOURCE.is_file():
        clip = work / "klip5s.mp4"
        subprocess.run(  # noqa: S603, S607
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(CLIP_SOURCE),
                "-t",
                "5",
                "-vf",
                "scale=-2:720",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-c:a",
                "aac",
                str(clip),
            ],
            check=True,
            timeout=120,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return clip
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
    proc: subprocess.Popen[str] | None = None
    try:
        editor_secret, auth_secret = _create_users(work)
        _step(results, "konta editor i authorized", True)
        sample = _sample(work)
        _step(results, "próbka 720p", sample.is_file() and sample.stat().st_size > 0)

        port = _free_port()
        base = f"http://127.0.0.1:{port}"
        env = os.environ.copy()
        env["ANON_DATA_DIR"] = str(work / "runtime")  # dane zadań poza repozytorium
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        nopass = {k: v for k, v in env.items() if k != "ANON_MASTER_PASSPHRASE"}
        refused = subprocess.run(  # serwer bez hasła nie wstaje
            [sys.executable, str(REPO / "scripts" / "run_server.py"), "--no-prompt"],
            cwd=REPO,
            env=nopass,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        _step(
            results,
            "serwer bez hasła nie startuje",
            refused.returncode == 2 and "hasła" in refused.stderr,
            f"kod {refused.returncode}",
        )
        proc = subprocess.Popen(
            [sys.executable, str(REPO / "scripts" / "run_server.py"), "--port", str(port)],
            cwd=REPO,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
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
            deadline = time.time() + 600
            while time.time() < deadline and job_id:
                polled = client.get(f"/jobs/{job_id}", headers=auth)
                if polled.status_code == 200:
                    seen = str(polled.json().get("status", ""))
                    if seen in {"review", "error"}:
                        break
                time.sleep(1)
            _step(results, "status zadania review", seen == "review", seen or "brak")

            listed = client.get("/jobs", headers=auth)
            jobs = listed.json() if listed.status_code == 200 else []
            _step(
                results,
                "GET /jobs zawiera zadanie w review",
                isinstance(jobs, list)
                and any(j.get("job_id") == job_id and j.get("status") == "review" for j in jobs),
                f"HTTP {listed.status_code}",
            )

            detections = client.get(f"/jobs/{job_id}/detections", headers=auth) if job_id else None
            found = (
                detections.json()
                if detections is not None and detections.status_code == 200
                else []
            )
            det_ok = isinstance(found, list) and len(found) > 0
            _step(
                results,
                "prawdziwe detekcje (niepusta lista)",
                det_ok,
                f"{len(found)} detekcji" if isinstance(found, list) else "zła odpowiedź",
            )

            report = client.get(f"/jobs/{job_id}/report", headers=auth) if job_id else None
            report_body = report.json() if report is not None and report.status_code == 200 else {}
            _step(
                results,
                "raport z detekcji",
                report is not None
                and report.status_code == 200
                and {"faces", "plates", "text", "speech", "anonymized_total"} <= set(report_body),
                f"HTTP {report.status_code}" if report else "brak zadania",
            )

            if job_id and isinstance(found, list) and found:
                patched = client.patch(
                    f"/jobs/{job_id}/detections/{found[0]['id']}",
                    json={"status": "rejected"},
                    headers=auth,
                )
                _step(
                    results,
                    "odrzucenie detekcji",
                    patched.status_code == 200,
                    f"HTTP {patched.status_code}",
                )
            else:
                _step(results, "odrzucenie detekcji", False, "brak detekcji")

            manual = (
                client.post(
                    f"/jobs/{job_id}/detections",
                    json={
                        "type": "face",
                        "start_ms": 0,
                        "end_ms": 400,
                        "bbox": [0.05, 0.05, 0.15, 0.15],
                    },
                    headers=auth,
                )
                if job_id
                else None
            )
            _step(
                results,
                "maska ręczna",
                manual is not None and manual.status_code == 200,
                f"HTTP {manual.status_code}" if manual else "brak zadania",
            )
            stale = client.get(f"/jobs/{job_id}", headers=auth).json() if job_id else {}
            _step(results, "preview_stale po korekcie", stale.get("preview_stale") is True)

            blocked = client.post(f"/jobs/{job_id}/approve", headers=auth) if job_id else None
            _step(
                results,
                "approve przed renderem: 409 preview_stale",
                blocked is not None
                and blocked.status_code == 409
                and blocked.json().get("code") == "preview_stale",
                f"HTTP {blocked.status_code}" if blocked is not None else "brak zadania",
            )

            rendered = client.post(f"/jobs/{job_id}/render", headers=auth) if job_id else None
            _step(
                results,
                "render 202",
                rendered is not None and rendered.status_code == 202,
                f"HTTP {rendered.status_code}" if rendered else "brak zadania",
            )
            seen_render = ""
            deadline = time.time() + 600
            while time.time() < deadline and job_id:
                polled = client.get(f"/jobs/{job_id}", headers=auth)
                if polled.status_code == 200:
                    seen_render = str(polled.json().get("status", ""))
                    if seen_render in {"review", "error"}:
                        break
                time.sleep(1)
            after_render = client.get(f"/jobs/{job_id}", headers=auth).json() if job_id else {}
            _step(
                results,
                "render wraca do review",
                seen_render == "review" and after_render.get("preview_stale") is False,
                seen_render or "brak",
            )

            link_resp = (
                client.post(f"/jobs/{job_id}/preview-link", headers=auth) if job_id else None
            )
            preview_url = (
                str(link_resp.json().get("url", ""))
                if link_resp is not None and link_resp.status_code == 200
                else ""
            )
            preview = client.get(preview_url) if preview_url else None
            ranged = (
                client.get(preview_url, headers={"Range": "bytes=0-31"}) if preview_url else None
            )
            preview_code = preview.status_code if preview is not None else 0
            range_code = ranged.status_code if ranged is not None else 0
            _step(
                results,
                "podgląd wyniku i Range 206",
                preview_code == 200 and range_code == 206,
                f"HTTP {preview_code}/{range_code}",
            )

            approved = client.post(f"/jobs/{job_id}/approve", headers=auth) if job_id else None
            _step(
                results,
                "zatwierdzenie",
                approved is not None and approved.status_code == 200,
                f"HTTP {approved.status_code}" if approved else "brak zadania",
            )
            published = work / "runtime" / "published" / str(job_id)
            _step(
                results,
                "kopia w published/",
                bool(job_id) and published.is_dir() and (published / "report.json").is_file(),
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
                try:
                    body = good.json()
                except ValueError:
                    body = {}
                restored = isinstance(body, dict) and body.get("restored") is True
                _step(
                    results,
                    "restore z nowym kodem (200)",
                    good.status_code == 200 and restored,
                    f"HTTP {good.status_code}",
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

    failed = sum(1 for _name, ok in results if not ok)
    print(f"wynik: {len(results) - failed} PASS, {failed} FAIL")
    return 1 if failed or not results else 0


if __name__ == "__main__":
    raise SystemExit(main())
