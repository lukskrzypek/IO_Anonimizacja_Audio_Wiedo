"""Testy profili i JobConfig (poprawne oraz odrzucane konfiguracje)."""

from __future__ import annotations

from pathlib import Path

import pytest

from core.config import ConfigError, JobConfig, load_profile
from core.errors import ValidationError

CONTRACT_EXAMPLE = {
    "scope": ["face", "txt", "audio"],
    "voice_mode": "mute",
    "reporter_photos": ["path/a.jpg"],
    "retention_days": 14,
    "language": "pl",
}


def test_load_dev_and_gpu() -> None:
    dev = load_profile("dev")
    gpu = load_profile("gpu")

    assert dev.device == "cpu"
    assert dev.max_detection_resolution == 720
    assert dev.face_model == "placeholder-face-cpu"
    assert dev.samples_dir == Path("data/samples")
    assert gpu.device == "cuda"
    assert gpu.max_detection_resolution == 2160
    assert gpu.asr_model == "placeholder-asr-gpu"


def test_default_profile_is_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_PROFILE", raising=False)
    assert load_profile().device == "cpu"


def test_profile_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_PROFILE", "gpu")
    assert load_profile().device == "cuda"


def test_unknown_profile() -> None:
    with pytest.raises(ConfigError, match="Nieznany profil"):
        load_profile("staging")


def _write_profile(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "profiles.yaml"
    path.write_text(body, encoding="utf-8")
    return path


def test_bad_device(tmp_path: Path) -> None:
    path = _write_profile(
        tmp_path,
        """
dev:
  device: tpu
  face_model: m
  text_model: m
  asr_model: m
  max_detection_resolution: 720
  data_dir: data
  samples_dir: data/samples
  output_dir: data/output
  mappings_dir: data/mappings
""",
    )
    with pytest.raises(ConfigError, match="device"):
        load_profile("dev", path)


def test_missing_field(tmp_path: Path) -> None:
    path = _write_profile(
        tmp_path,
        """
dev:
  device: cpu
  face_model: m
""",
    )
    with pytest.raises(ConfigError, match="nie ma pól"):
        load_profile("dev", path)


@pytest.mark.parametrize("height", ["0", "-1", '"720"'])
def test_bad_resolution(tmp_path: Path, height: str) -> None:
    path = _write_profile(
        tmp_path,
        f"""
dev:
  device: cpu
  face_model: m
  text_model: m
  asr_model: m
  max_detection_resolution: {height}
  data_dir: data
  samples_dir: data/samples
  output_dir: data/output
  mappings_dir: data/mappings
""",
    )
    with pytest.raises(ConfigError, match="max_detection_resolution|niepoprawne pola"):
        load_profile("dev", path)


def test_job_config_from_contract_example() -> None:
    job = JobConfig.from_dict(CONTRACT_EXAMPLE)
    assert job.scope == ("face", "txt", "audio")
    assert job.voice_mode == "mute"
    assert job.reporter_photos == ("path/a.jpg",)
    assert job.retention_days == 14
    assert job.language == "pl"


def test_job_config_defaults() -> None:
    job = JobConfig(scope=("face",))
    assert job.voice_mode == "mute"
    assert job.reporter_photos == ()
    assert job.retention_days == 14
    assert job.language == "pl"


@pytest.mark.parametrize("days", [5, 30])
def test_retention_bounds(days: int) -> None:
    assert JobConfig(scope=("audio",), retention_days=days).retention_days == days


def test_job_config_round_trip() -> None:
    job = JobConfig.from_dict(CONTRACT_EXAMPLE)
    assert JobConfig.from_dict(job.to_dict()) == job
    assert job.to_dict() == CONTRACT_EXAMPLE


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"scope": []}, "scope_empty"),
        ({"scope": ["plate"]}, "scope_invalid"),
        ({"scope": ["face", "face"]}, "scope_invalid"),
        ({"scope": ["face"], "retention_days": 4}, "retention_out_of_range"),
        ({"scope": ["face"], "retention_days": 31}, "retention_out_of_range"),
        ({"scope": ["face"], "retention_days": True}, "retention_out_of_range"),
        ({"scope": ["face"], "voice_mode": "pitch"}, "voice_mode_invalid"),
        ({"scope": ["face"], "language": "de"}, "language_invalid"),
        ({"voice_mode": "mute"}, "scope_empty"),
    ],
)
def test_invalid_job_config(payload: dict[str, object], code: str) -> None:
    with pytest.raises(ValidationError) as caught:
        JobConfig.from_dict(payload)
    assert caught.value.code == code


def test_upload_limit_and_photos_dir_defaults_and_overrides(tmp_path: Path) -> None:
    dev = load_profile("dev")
    assert dev.max_upload_bytes == 2 * 1024**3
    assert dev.photos_dir == Path("data/reporter_photos")
    path = _write_profile(
        tmp_path,
        """
dev:
  device: cpu
  face_model: m
  text_model: m
  asr_model: m
  max_detection_resolution: 720
  data_dir: d
  samples_dir: d/s
  output_dir: d/o
  mappings_dir: d/m
""",
    )
    bare = load_profile("dev", path)
    assert bare.max_upload_bytes == 2 * 1024**3
    assert bare.photos_dir == Path("d") / "reporter_photos"


@pytest.mark.parametrize("value", ["0", "-5", '"duzo"', "true"])
def test_bad_max_upload_bytes(tmp_path: Path, value: str) -> None:
    path = _write_profile(
        tmp_path,
        f"""
dev:
  device: cpu
  face_model: m
  text_model: m
  asr_model: m
  max_detection_resolution: 720
  data_dir: d
  samples_dir: d/s
  output_dir: d/o
  mappings_dir: d/m
  max_upload_bytes: {value}
""",
    )
    with pytest.raises(ConfigError, match="max_upload_bytes"):
        load_profile("dev", path)
