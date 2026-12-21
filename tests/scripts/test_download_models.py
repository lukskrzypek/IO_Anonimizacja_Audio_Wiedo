"""scripts/download_models.py: skróty z docs/decyzje.md, idempotencja, odrzucanie złych plików."""

import hashlib
from pathlib import Path

import download_models as dm
import pytest


def test_hashes_table_covers_all_downloaded_files():
    hashes = dm.load_hashes()
    assert f"yunet/{dm.YUNET_FILE}" in hashes
    assert len(hashes[f"textdet/{dm.TEXTDET_FILE}"]) == 64
    for name in dm.PROFILE_PLATES.values():
        assert len(hashes[f"plates/{name}"]) == 64
    for size in dm.WHISPER_REPOS:
        for name in dm.whisper_files(size):
            assert len(hashes[f"faster-whisper-{size}/{name}"]) == 64


def test_profiles_map_to_planned_models():
    assert dm.PROFILE_WHISPER == {"dev": "base", "gpu": "small"}
    assert dm.PROFILE_PLATES == {
        "dev": "yolo-v9-t-640-license-plates-end2end.onnx",
        "gpu": "yolo-v9-s-608-license-plates-end2end.onnx",
    }
    assert all(len(rev) == 40 for _, rev in dm.WHISPER_REPOS.values())  # commit, nie gałąź


def test_matching_file_is_not_touched(tmp_path: Path):
    dest = tmp_path / "x.onnx"
    dest.write_bytes(b"abc")
    want = hashlib.sha256(b"abc").hexdigest()
    mtime = dest.stat().st_mtime_ns
    assert dm.fetch_verified("file:///nie-uzywane", dest, want) is False
    assert dest.stat().st_mtime_ns == mtime


def test_wrong_hash_is_rejected_and_existing_file_kept(tmp_path: Path):
    src = tmp_path / "src.bin"
    src.write_bytes(b"nowe")
    dest = tmp_path / "x.onnx"
    dest.write_bytes(b"stare")
    with pytest.raises(dm.DownloadError, match="SHA-256"):
        dm.fetch_verified(src.as_uri(), dest, "0" * 64)
    assert dest.read_bytes() == b"stare"
    assert not list(tmp_path.glob("*.part"))


def test_download_replaces_after_verification(tmp_path: Path):
    src = tmp_path / "src.bin"
    src.write_bytes(b"dobre")
    dest = tmp_path / "sub" / "x.onnx"
    assert dm.fetch_verified(src.as_uri(), dest, hashlib.sha256(b"dobre").hexdigest()) is True
    assert dest.read_bytes() == b"dobre"


def test_missing_decyzje_is_clear_error(tmp_path: Path):
    with pytest.raises(dm.DownloadError, match="SHA-256"):
        dm.load_hashes(tmp_path / "brak.md")
