"""Upload dużego pliku: pamięć nie rośnie z rozmiarem i pętla zdarzeń nie jest blokowana.

Treść jest generowana leniwie kawałkami po 1 MiB (nic nie leży w pamięci testu). Pomiar dla
pełnego 1 GB na żywym serwerze robi ``scripts/measure_upload.py``; tu 256 MB w procesie.
"""

from __future__ import annotations

import asyncio
import time
import tracemalloc
from collections.abc import AsyncIterator
from pathlib import Path

from api.uploads import receive_upload

CHUNK = 1024 * 1024
TOTAL_MB = 256
BOUNDARY = "granica-testowa"
PEAK_LIMIT_BYTES = 32 * 1024 * 1024  # dużo mniej niż plik (256 MB), niezależne od jego rozmiaru
MAX_LOOP_GAP_SECONDS = 0.5


class FakeRequest:
    """Minimalna atrapa ``Request``: nagłówki i strumień multipart."""

    def __init__(self, total_mb: int) -> None:
        self.headers = {"content-type": f"multipart/form-data; boundary={BOUNDARY}"}
        self._total_mb = total_mb

    async def stream(self) -> AsyncIterator[bytes]:
        head = (
            f"--{BOUNDARY}\r\n"
            'Content-Disposition: form-data; name="file"; filename="duzy.mp4"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
        ).encode()
        yield head + b"\x00\x00\x00\x18ftypisom" + b"\x00" * (CHUNK - 12 - len(head))
        block = b"\x00" * CHUNK
        for _ in range(self._total_mb - 1):
            yield block
            await asyncio.sleep(0)
        yield f"\r\n--{BOUNDARY}--\r\n".encode()


async def _run(tmp_dir: Path) -> tuple[int, float, int]:
    gaps: list[float] = []
    done = asyncio.Event()

    async def ticker() -> None:  # jak inne żądania API: musi dostawać sterowanie w trakcie uploadu
        last = time.monotonic()
        while not done.is_set():
            await asyncio.sleep(0.01)
            now = time.monotonic()
            gaps.append(now - last)
            last = now

    task = asyncio.create_task(ticker())
    tracemalloc.start()
    try:
        result = await receive_upload(FakeRequest(TOTAL_MB), tmp_dir, 2 * 1024**3)  # type: ignore[arg-type]
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
        done.set()
        await task
    size = result.size
    assert result.tmp_path is not None and result.tmp_path.stat().st_size == size
    result.discard()
    return size, max(gaps, default=0.0), peak


def test_large_upload_streams_without_memory_growth_and_without_blocking_loop(tmp_path):
    size, worst_gap, peak = asyncio.run(_run(tmp_path))
    assert size >= TOTAL_MB * CHUNK - 1024
    assert peak < PEAK_LIMIT_BYTES, (
        f"szczyt pamięci {peak / 1e6:.1f} MB przy pliku {size / 1e6:.0f} MB"
    )
    assert worst_gap < MAX_LOOP_GAP_SECONDS, f"pętla zdarzeń stała {worst_gap:.2f} s"
    assert list(tmp_path.iterdir()) == []  # plik tymczasowy sprzątnięty
