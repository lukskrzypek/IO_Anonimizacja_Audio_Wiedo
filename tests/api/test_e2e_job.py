"""E2E (slow): upload 5 s -> worker -> korekta -> render -> approve -> restore.

Bez atrap workera i pipeline: ``python -m src.core.worker`` startuje jako podproces kolejki, ładuje
moduły ``dev`` (CPU), a wynik czytamy przez API. Klip to pierwsze 5 s ``data/samples/video1.mp4``.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest

import api.queue as api_queue
from api.queue import launch_worker as real_launch_worker  # przed podmianą przez conftest
from tests.api.conftest import (
    AUTHORIZED,
    EDITOR,
    HAS_FFPROBE,
    assert_error,
    post_job,
    session_headers,
    set_profile,
    wait_for_status,
)

SOURCE = api_queue.datadir.REPO_ROOT / "data" / "samples" / "video1.mp4"
MASTER = "haslo-glowne-testowe"  # to samo, które fixture ``sec`` ustawia w security
CLIP_SECONDS = 5
MANUAL_BOX = [0.05, 0.75, 0.2, 0.2]  # szczegółowy fragment pierwszej klatki video1

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(not HAS_FFPROBE, reason="brak ffmpeg/ffprobe w PATH"),
    pytest.mark.skipif(not SOURCE.is_file(), reason="brak data/samples/video1.mp4"),
]


@pytest.fixture
def real_worker(tmp_path, monkeypatch):
    """Prawdziwy launcher; magazyn kluczy z testu przekazany workerowi tak jak w produkcji."""
    monkeypatch.setenv("ANON_SECURITY_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(api_queue, "launch_worker", real_launch_worker)
    api_queue.set_passphrase(MASTER)
    from audio.pipeline import register as register_audio
    from core import bootstrap, registry
    from vision.video import register as register_video

    def real_register() -> dict[str, bool]:
        """Prawdziwe moduły w procesie API: restore i maski ręczne potrzebują rejestru.

        Nie wolno brać ``bootstrap.register_all``: autouse ``_no_real_modules`` już
        podmienił tę nazwę na atrapę, zanim ta fixture się uruchomi.
        """
        register_video()
        register_audio()
        return {
            "video": not registry.is_video_stub(),
            "audio": not registry.is_audio_stub(),
        }

    monkeypatch.setattr(bootstrap, "register_all", real_register)
    real_register()
    yield
    api_queue.set_passphrase(None)


@pytest.fixture(scope="module")
def clip_bytes(tmp_path_factory) -> bytes:
    out = tmp_path_factory.mktemp("klip") / "klip5s.mp4"
    subprocess.run(  # noqa: S603, S607
        [
            *("ffmpeg", "-v", "error", "-y", "-i", str(SOURCE), "-t", str(CLIP_SECONDS)),
            *("-vf", "scale=-2:720", "-c:v", "libx264", "-preset", "veryfast", "-c:a", "aac"),
            str(out),
        ],
        check=True,
        timeout=120,
    )
    return out.read_bytes()


def _detail_in_manual_box(path: Path) -> float:
    """Średnia różnica sąsiednich pikseli: po maskowaniu znikają drobne szczegóły."""
    import cv2

    video = cv2.VideoCapture(str(path))
    try:
        ok, frame = video.read()
        assert ok
    finally:
        video.release()
    height, width = frame.shape[:2]
    x, y, w, h = MANUAL_BOX
    region = frame[int(y * height) : int((y + h) * height), int(x * width) : int((x + w) * width)]
    return float(np.abs(np.diff(region.astype(float), axis=1)).mean())


def test_upload_correct_render_approve_restore(real_worker, client, accounts, clip_bytes, data_dir):
    set_profile(client, max_upload_bytes=200 * 1024 * 1024)
    from core.registry import get_video_originals

    assert get_video_originals() is not None
    headers = session_headers(client, accounts, EDITOR)
    resp = post_job(client, headers, clip_bytes, filename="klip5s.mp4", config={"scope": ["face"]})
    assert resp.status_code == 200, resp.text
    job_id = resp.json()["job_id"]

    first = client.get(f"/jobs/{job_id}", headers=headers).json()
    assert first["status"] in {"queued", "running"}
    body = wait_for_status(client, headers, job_id, "review", timeout=600)

    assert body["progress"] == 100 and body["preview_stale"] is False
    assert isinstance(body["warnings"], list)
    dets = client.get(f"/jobs/{job_id}/detections", headers=headers).json()
    assert isinstance(dets, list)
    for det in dets:
        assert det["type"] in {"face", "plate", "text", "speech_pii", "voice"}
        assert 0 <= det["start_ms"] <= det["end_ms"]
    job_dir = data_dir / "jobs" / job_id
    assert (job_dir / "output.mp4").stat().st_size > 0
    before = _detail_in_manual_box(job_dir / "output.mp4")
    assert not list((data_dir / "tmp").iterdir())
    assert not list(data_dir.glob("job-*"))

    if dets:
        patched = client.patch(
            f"/jobs/{job_id}/detections/{dets[0]['id']}",
            json={"status": "rejected"},
            headers=headers,
        )
        assert patched.status_code == 200
    manual = client.post(
        f"/jobs/{job_id}/detections",
        json={"type": "face", "start_ms": 0, "end_ms": 400, "bbox": MANUAL_BOX},
        headers=headers,
    )
    assert manual.status_code == 200, manual.text
    assert client.get(f"/jobs/{job_id}", headers=headers).json()["preview_stale"] is True
    blocked = client.post(f"/jobs/{job_id}/approve", headers=headers)
    assert_error(blocked, 409, "preview_stale")
    published = data_dir / "published" / job_id
    assert not published.exists()

    rendered = client.post(f"/jobs/{job_id}/render", headers=headers)
    assert rendered.status_code == 202, rendered.text
    after = wait_for_status(client, headers, job_id, "review", timeout=600)
    assert after["preview_stale"] is False
    assert "render_stub" not in after["warnings"]

    link = client.post(f"/jobs/{job_id}/preview-link", headers=headers).json()["url"]
    preview = client.get(link)
    assert preview.status_code == 200
    assert preview.content == (job_dir / "output.mp4").read_bytes()
    ranged = client.get(link, headers={"Range": "bytes=0-15"})
    assert ranged.status_code == 206 and ranged.content == preview.content[:16]

    approved = client.post(f"/jobs/{job_id}/approve", headers=headers)
    assert approved.status_code == 200
    assert (published / "report.json").is_file()
    media = published / "klip5s.mp4"
    assert media.read_bytes() == preview.content
    assert _detail_in_manual_box(media) < before * 0.5

    auth = session_headers(client, accounts, AUTHORIZED)
    accounts.next_step()
    restored = client.post(
        f"/jobs/{job_id}/restore",
        json={"totp_code": accounts.code(AUTHORIZED[0])},
        headers=auth,
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["restored"] is True
    assert (job_dir / "output_restored.mp4").is_file()
