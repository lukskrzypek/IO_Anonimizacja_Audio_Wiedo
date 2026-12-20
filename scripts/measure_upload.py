#!/usr/bin/env python3
"""Pomiar uploadu dużego pliku na żywym serwerze: pamięć procesu API i responsywność.

    python scripts/measure_upload.py [--size-mb 1024]

Startuje ``scripts/run_server.py`` (dane w katalogu tymczasowym), wysyła strumieniowo plik o
podanym rozmiarze (treść generowana leniwie, nic nie leży w pamięci klienta), a równolegle co 0,1 s
pyta ``GET /jobs/<nieistniejące>`` (404 to też odpowiedź) i próbkuje RSS serwera. Wypisuje szczyt
RSS względem stanu przed uploadem oraz największe i średnie opóźnienie GET. Kod wyjścia 1, gdy
przyrost RSS przekracza 25% rozmiaru pliku albo opóźnienie GET > 2 s.

Plik ma poprawną sygnaturę ``ftyp``, ale nie jest filmem, więc serwer odrzuci go po zapisie (422).
"""

from __future__ import annotations

import argparse
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smoke_api as smoke  # noqa: E402

BOUNDARY = "granica-pomiaru"
CHUNK = 1024 * 1024
MAX_RSS_GROWTH_RATIO = 0.25
MAX_GET_SECONDS = 2.0


def rss_mb(pid: int) -> float:
    """RSS procesu w MB (Linux: /proc, Windows: tasklist); -1, gdy nie da się odczytać."""
    status = Path(f"/proc/{pid}/status")
    if status.is_file():
        for line in status.read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) / 1024
    if sys.platform == "win32":
        out = subprocess.run(  # noqa: S603, S607
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        ).stdout.strip()
        cells = [c.strip('"') for c in out.split('","')]
        if len(cells) >= 5:
            digits = "".join(ch for ch in cells[4].split(" K")[0] if ch.isdigit())
            if digits:
                return int(digits) / 1024
    return -1.0


def child_pids(pid: int) -> list[int]:
    """Dzieci procesu (Windows: launcher venv uruchamia prawdziwy interpreter jako potomka)."""
    if sys.platform != "win32":
        return []
    script = f"(Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid}').ProcessId"
    out = subprocess.run(  # noqa: S603, S607
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    ).stdout
    return [int(x) for x in out.split() if x.isdigit()]


def tree_rss_mb(pids: list[int]) -> float:
    return sum(max(rss_mb(p), 0.0) for p in pids)


def body(size_mb: int) -> Iterator[bytes]:
    yield (
        f"--{BOUNDARY}\r\n"
        'Content-Disposition: form-data; name="config"\r\n\r\n'
        '{"scope": ["face"]}\r\n'
        f"--{BOUNDARY}\r\n"
        'Content-Disposition: form-data; name="file"; filename="duzy.mp4"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode()
    yield b"\x00\x00\x00\x18ftypisom" + b"\x00" * (CHUNK - 12)
    block = b"\x00" * CHUNK
    for _ in range(size_mb - 1):
        yield block
    yield f"\r\n--{BOUNDARY}--\r\n".encode()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--size-mb", type=int, default=1024)
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="anon-upload-"))
    proc: subprocess.Popen[bytes] | None = None
    try:
        editor_secret, _ = smoke._create_users(work)
        port = smoke._free_port()
        base = f"http://127.0.0.1:{port}"
        env = os.environ.copy()
        env["ANON_DATA_DIR"] = str(work / "runtime")
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        proc = subprocess.Popen(  # noqa: S603
            [sys.executable, str(smoke.REPO / "scripts" / "run_server.py"), "--port", str(port)],
            cwd=smoke.REPO,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if not smoke._wait_ready(base, proc):  # type: ignore[arg-type]
            print("FAIL  serwer nie wstał")
            return 1
        with httpx.Client(base_url=base, timeout=600.0) as client:
            status, token, _ = smoke._login(client, "editor", editor_secret)
            if status != 200:
                print(f"FAIL  logowanie HTTP {status}")
                return 1
            auth = {"Authorization": f"Bearer {token}"}
            pids = [proc.pid, *child_pids(proc.pid)]
            baseline = tree_rss_mb(pids)
            peak = baseline
            latencies: list[float] = []
            done = threading.Event()

            def probe() -> None:
                nonlocal peak
                with httpx.Client(base_url=base, timeout=30.0) as probe_client:
                    while not done.is_set():
                        started = time.perf_counter()
                        probe_client.get("/jobs/job_000000000000", headers=auth)
                        latencies.append(time.perf_counter() - started)
                        peak = max(peak, tree_rss_mb(pids))
                        time.sleep(0.1)

            thread = threading.Thread(target=probe)
            thread.start()
            started = time.perf_counter()
            resp = client.post(
                "/jobs",
                headers={
                    **auth,
                    "Content-Type": f"multipart/form-data; boundary={BOUNDARY}",
                },
                content=body(args.size_mb),
            )
            elapsed = time.perf_counter() - started
            done.set()
            thread.join()
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(work, ignore_errors=True)

    growth = peak - baseline
    worst = max(latencies, default=0.0)
    mean = statistics.fmean(latencies) if latencies else 0.0
    print(f"upload {args.size_mb} MB: HTTP {resp.status_code} w {elapsed:.1f} s")
    print(f"RSS serwera: przed {baseline:.0f} MB, szczyt {peak:.0f} MB, przyrost {growth:.0f} MB")
    print(
        f"GET w trakcie uploadu: {len(latencies)} próbek, średnio {mean:.3f} s, max {worst:.3f} s"
    )
    ok = 0 <= growth <= args.size_mb * MAX_RSS_GROWTH_RATIO and worst <= MAX_GET_SECONDS
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
