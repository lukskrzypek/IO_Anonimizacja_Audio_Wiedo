"""A3.3: zapis zaszyfrowanych oryginałów i ``core.restore_original`` (FR-10), round-trip."""

from __future__ import annotations

import io
import shutil
import subprocess
import wave
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pyotp
import pytest

import security
from audio.pipeline import extract_original_segments
from core.config import JobConfig
from core.errors import MediaError, ValidationError
from core.pipeline import run_pipeline
from core.registry import (
    register_audio,
    register_audio_originals,
    register_video,
    register_video_originals,
)
from core.restore import restore_original, save_originals
from core.types import Detection
from security import config as sec_config
from security.db import connect
from tests.test_pipeline import _ffmpeg, _profile, _registry_defaults  # noqa: F401
from vision.originals import (
    extract_original_patches,
    iter_original_patches,
    registry_extract,
    registry_restore,
    restore_patches,
    unpack_patch,
)
from vision.settings import load_vision_settings
from vision.video import mask_video

pytestmark = pytest.mark.slow  # kodowanie klipów, round-trip przez ffmpeg

JOB = "job_0123456789ab"
AUTHORIZED = ("uprawniony_test", "haslo-uprawnionego-1")
EDITOR = ("edytor_test", "haslo-edytora-1")
PSNR_MIN_DB = 35.0  # próg dla obszaru maski po odzyskaniu (H.264 crf 12 -> crf 18 yuv420)
FACE = Detection("det_v0001", "face", 500, 3500, (0.10, 0.20, 0.20, 0.30), None, 0.9, None, "auto")
TEXT = Detection("det_v0002", "text", 1000, 4000, (0.55, 0.10, 0.30, 0.10), None, 0.9, None, "auto")
SPEECH = Detection(
    "det_a0001", "speech_pii", 1500, 2500, None, None, 0.8, "phone", "auto"
)  # fragment mowy
VIDEO_DETECTIONS = [FACE, TEXT]


@pytest.fixture(autouse=True)
def sec(tmp_path: Path) -> Iterator[None]:
    security.configure(tmp_path / "secdata", "haslo-glowne-testowe")
    yield
    security.reset()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> dict[str, float]:
    state = {"t": 1_800_000_000.0}
    monkeypatch.setattr(sec_config, "now", lambda: state["t"])
    return state


class Accounts:
    def __init__(self, clock: dict[str, float]) -> None:
        self.clock = clock
        self.secrets = {
            AUTHORIZED[0]: security.create_user(*AUTHORIZED, role="authorized"),
            EDITOR[0]: security.create_user(*EDITOR),
        }

    def code(self, login: str) -> str:
        return pyotp.TOTP(self.secrets[login]).at(self.clock["t"])

    def session(self, who: tuple[str, str]) -> Any:
        return security.authenticate(who[0], who[1], self.code(who[0]))

    def next_step(self) -> None:
        self.clock["t"] += 31


@pytest.fixture
def accounts(clock: dict[str, float]) -> Accounts:
    return Accounts(clock)


@pytest.fixture(scope="module")
def source(tmp_path_factory: pytest.TempPathFactory) -> Path:
    if shutil.which("ffmpeg") is None:
        pytest.skip("Brak ffmpeg.")
    path = tmp_path_factory.mktemp("restore_media") / "klip.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=10:duration=5",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=5:sample_rate=44100",
        "-ac", "1", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "10",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-shortest", str(path),
    )  # fmt: skip
    return path


def _mute_processor(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
    with wave.open(input_path, "rb") as reader:
        params = reader.getparams()
        raw = reader.readframes(reader.getnframes())
    samples = np.frombuffer(raw, dtype="<i2").reshape(-1, params.nchannels).copy()
    start = round(SPEECH.start_ms * params.framerate / 1000)
    end = round(SPEECH.end_ms * params.framerate / 1000)
    samples[start:end] = 0
    with wave.open(output_path, "wb") as writer:
        writer.setparams(params)
        writer.writeframes(samples.astype("<i2").tobytes())
    return [SPEECH]


def _mask_processor(input_path: str, output_path: str, config: JobConfig) -> list[Detection]:
    mask_video(input_path, output_path, VIDEO_DETECTIONS, load_vision_settings("dev"))
    return list(VIDEO_DETECTIONS)


def _wire_modules() -> None:
    register_video(_mask_processor)
    register_video_originals(registry_extract, registry_restore)
    register_audio(_mute_processor)
    register_audio_originals(extract_original_segments)


@pytest.fixture
def anonymized(source: Path, tmp_path: Path, accounts: Accounts) -> dict[str, Any]:
    _wire_modules()
    profile = _profile(tmp_path / "work")
    result = run_pipeline(source, JobConfig(scope=("face", "txt", "audio")), profile, job_id=JOB)
    return {"result": result, "profile": profile, "source": source}


def _frame(path: Path, second: float) -> np.ndarray[Any, Any]:
    import cv2

    capture = cv2.VideoCapture(str(path))
    capture.set(cv2.CAP_PROP_POS_MSEC, second * 1000)
    ok, image = capture.read()
    capture.release()
    assert ok
    return np.asarray(image)


def _region(frame: np.ndarray[Any, Any], det: Detection) -> np.ndarray[Any, Any]:
    from vision.masking import pixel_region

    assert det.bbox is not None
    height, width = frame.shape[:2]
    region = pixel_region(det.bbox, width, height, load_vision_settings("dev").mask_padding)
    assert region is not None
    x0, y0, x1, y1 = region
    return frame[y0:y1, x0:x1]


def _psnr(a: np.ndarray[Any, Any], b: np.ndarray[Any, Any]) -> float:
    mse = float(np.mean((a.astype(np.float64) - b.astype(np.float64)) ** 2))
    return 99.0 if mse == 0 else float(10 * np.log10(255.0**2 / mse))


def _pcm(path: Path) -> np.ndarray[Any, Any]:
    done = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
         "-f", "s16le", "-"],
        capture_output=True,
        check=True,
    )  # fmt: skip
    return np.frombuffer(done.stdout, dtype="<i2").astype(np.float64)


def _rms(samples: np.ndarray[Any, Any], start_ms: int, end_ms: int) -> float:
    chunk = samples[start_ms * 16 : end_ms * 16]
    return float(np.sqrt(np.mean(chunk**2)))


def _events() -> list[str]:
    return [row["event"] for row in security.read_audit() if row["job_id"] == JOB]


def test_roundtrip_restores_masked_regions_and_audio(
    anonymized: dict[str, Any], accounts: Accounts, capsys: pytest.CaptureFixture[str]
) -> None:
    result = anonymized["result"]
    source: Path = anonymized["source"]
    assert "save_originals" in result.timings
    masked = result.output_path
    session = accounts.session(AUTHORIZED)
    accounts.next_step()
    restored = restore_original(session, JOB, accounts.code(AUTHORIZED[0]), anonymized["profile"])
    assert restored == masked.with_name("klip_anonymized_restored.mp4")
    assert restored.is_file()
    assert masked.is_file()  # anonimizowany plik zostaje

    for det, second in ((FACE, 2.0), (TEXT, 3.0)):
        original = _region(_frame(source, second), det)
        after_mask = _region(_frame(masked, second), det)
        after_restore = _region(_frame(restored, second), det)
        masked_psnr = _psnr(original, after_mask)
        restored_psnr = _psnr(original, after_restore)
        with capsys.disabled():
            print(
                f"\nPSNR {det.type}: maska {masked_psnr:.1f} dB, odzyskane {restored_psnr:.1f} dB"
            )
        assert restored_psnr >= PSNR_MIN_DB
        assert masked_psnr < restored_psnr - 8

    original_audio = _pcm(source)
    masked_audio = _pcm(masked)
    restored_audio = _pcm(restored)
    inside = (SPEECH.start_ms + 100, SPEECH.end_ms - 100)
    assert _rms(masked_audio, *inside) < 0.05 * _rms(original_audio, *inside)
    assert _rms(restored_audio, *inside) == pytest.approx(_rms(original_audio, *inside), rel=0.2)
    assert _events() == ["originals_saved", "restore", "restore_completed"]
    assert security.verify_audit_chain()


def test_restored_lengths_match(anonymized: dict[str, Any], accounts: Accounts) -> None:
    session = accounts.session(AUTHORIZED)
    accounts.next_step()
    restored = restore_original(session, JOB, accounts.code(AUTHORIZED[0]), anonymized["profile"])
    done = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration",
         "-of", "csv=p=0", str(restored)],
        capture_output=True,
        check=True,
        text=True,
    )  # fmt: skip
    lengths = {line.split(",")[0]: float(line.split(",")[1]) for line in done.stdout.split()}
    assert abs(lengths["video"] - lengths["audio"]) <= 0.040


def test_wrong_totp_code_leaves_no_result(anonymized: dict[str, Any], accounts: Accounts) -> None:
    session = accounts.session(AUTHORIZED)
    accounts.next_step()
    with pytest.raises(security.AuthenticationError):
        restore_original(session, JOB, "000000", anonymized["profile"])
    assert not list(Path(anonymized["result"].output_path).parent.glob("*restored*"))
    assert _events() == ["originals_saved", "restore_denied"]


def test_wrong_role_is_denied(anonymized: dict[str, Any], accounts: Accounts) -> None:
    session = accounts.session(EDITOR)
    accounts.next_step()
    with pytest.raises(security.AuthorizationError):
        restore_original(session, JOB, accounts.code(EDITOR[0]), anonymized["profile"])
    assert not list(Path(anonymized["result"].output_path).parent.glob("*restored*"))
    assert _events() == ["originals_saved", "restore_denied"]


def test_totp_code_cannot_be_reused(anonymized: dict[str, Any], accounts: Accounts) -> None:
    session = accounts.session(AUTHORIZED)
    accounts.next_step()
    code = accounts.code(AUTHORIZED[0])
    restore_original(session, JOB, code, anonymized["profile"])
    with pytest.raises(security.AuthenticationError) as caught:
        restore_original(session, JOB, code, anonymized["profile"])
    assert caught.value.code == "totp_wait_next_code"


def test_tampered_blob_aborts_without_result(
    anonymized: dict[str, Any], accounts: Accounts
) -> None:
    with connect() as conn:
        row = conn.execute(
            "SELECT det_id, blob FROM mappings WHERE job_id=? AND det_id LIKE 'det_v0001.p%'",
            (JOB,),
        ).fetchone()
        data = bytearray(row[1])
        data[len(data) // 2] ^= 0x01
        conn.execute(
            "UPDATE mappings SET blob=? WHERE job_id=? AND det_id=?", (bytes(data), JOB, row[0])
        )
    session = accounts.session(AUTHORIZED)
    accounts.next_step()
    with pytest.raises(MediaError) as caught:
        restore_original(session, JOB, accounts.code(AUTHORIZED[0]), anonymized["profile"])
    assert caught.value.code == "restore_corrupted"
    output_dir = Path(anonymized["result"].output_path).parent
    assert not list(output_dir.glob("*restored*"))
    assert not list(output_dir.glob(".*partial*"))
    assert _events()[-2:] == ["restore", "restore_failed"]


def test_missing_mapping_is_a_clear_error(accounts: Accounts, tmp_path: Path) -> None:
    session = accounts.session(AUTHORIZED)
    accounts.next_step()
    with pytest.raises(ValidationError) as caught:
        restore_original(session, JOB, accounts.code(AUTHORIZED[0]), _profile(tmp_path))
    assert caught.value.code == "restore_no_mapping"
    assert "oryginał" in caught.value.message_pl
    assert _events() == ["restore", "restore_failed"]


def test_stored_blobs_are_encrypted_and_logs_are_clean(
    anonymized: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    with connect() as conn:
        rows = conn.execute("SELECT det_id, blob FROM mappings WHERE job_id=?", (JOB,)).fetchall()
    ids = {row[0] for row in rows}
    assert "_manifest" in ids
    assert "det_a0001" in ids
    assert any(i.startswith("det_v0001.p") for i in ids)
    for _, blob in rows:
        assert b"ANP1" not in blob
        assert b"RIFF" not in blob
        assert b"\x1a\x45\xdf\xa3" not in blob  # nagłówek EBML (MKV)
        assert str(anonymized["source"]).encode() not in blob
    audit_text = str(security.read_audit())
    assert str(anonymized["source"]) not in audit_text
    assert "ANP1" not in caplog.text


def test_rejected_detections_are_not_stored(source: Path, tmp_path: Path) -> None:
    _wire_modules()
    rejected = replace(TEXT, status="rejected")
    summary = save_originals(JOB, source, [FACE, rejected], tmp_path / "x.mp4")
    assert summary.video_parts >= 1
    keys = {row[0] for row in _mapping_rows()}
    assert not any(k.startswith("det_v0002") for k in keys)


def _mapping_rows() -> list[Any]:
    with connect() as conn:
        return conn.execute("SELECT det_id FROM mappings WHERE job_id=?", (JOB,)).fetchall()


def test_invalid_job_id_is_rejected(source: Path, tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as caught:
        save_originals("job_zly", source, [FACE], tmp_path / "x.mp4")
    assert caught.value.code == "job_id_invalid"


def test_long_tracks_are_split_into_parts_and_restored(source: Path, tmp_path: Path) -> None:
    settings = replace(load_vision_settings("dev"), restore_part_seconds=1.0)
    parts = dict(iter_original_patches(str(source), [FACE], settings=settings))
    assert len(parts) >= 3  # 3 s przy 10 kl./s i kawałkach po 1 s
    assert all(key.startswith("det_v0001.p") for key in parts)
    firsts = sorted(unpack_patch(blob)[0]["first_frame"] for blob in parts.values())
    assert firsts == sorted(set(firsts))
    masked = tmp_path / "masked.mp4"
    mask_video(str(source), str(masked), [FACE], settings)
    patch_dir = tmp_path / "patches"
    patch_dir.mkdir()
    for key, blob in parts.items():
        (patch_dir / f"{key}.anp").write_bytes(blob)
    out = tmp_path / "restored.mp4"
    pasted = restore_patches(str(masked), str(out), str(patch_dir), settings)
    assert pasted == sum(unpack_patch(b)[0]["frames"] for b in parts.values())
    original = _region(_frame(source, 2.0), FACE)
    assert _psnr(original, _region(_frame(out, 2.0), FACE)) >= PSNR_MIN_DB


def test_extract_original_patches_matches_contract(source: Path) -> None:
    patches = extract_original_patches(str(source), [FACE, SPEECH])
    assert patches and all(isinstance(v, bytes) for v in patches.values())
    assert all(k.startswith("det_v0001.p") for k in patches)  # audio nie jest wideo


def test_too_large_part_is_a_polish_error(source: Path) -> None:
    settings = load_vision_settings("dev")
    object.__setattr__(settings, "restore_max_blob_mb", 0)  # obejście walidacji, tylko w teście
    with pytest.raises(MediaError) as caught:
        dict(iter_original_patches(str(source), [FACE], settings=settings))
    assert caught.value.code == "patch_too_large"
    assert "za duży" in caught.value.message_pl


def test_corrupt_patch_file_is_rejected(tmp_path: Path, source: Path) -> None:
    (tmp_path / "x.anp").write_bytes(b"to nie jest fragment")
    with pytest.raises(MediaError) as caught:
        restore_patches(str(source), str(tmp_path / "o.mp4"), str(tmp_path))
    assert caught.value.code == "patch_invalid"


def test_blob_can_be_read_back_with_header(source: Path) -> None:
    key, blob = next(iter_original_patches(str(source), [FACE]))
    header, payload = unpack_patch(blob)
    assert key == "det_v0001.p0000"
    assert header["frames"] > 0 and len(header["region"]) == 4
    assert payload[:4] == b"\x1a\x45\xdf\xa3"
    assert io.BytesIO(payload).read(4)
