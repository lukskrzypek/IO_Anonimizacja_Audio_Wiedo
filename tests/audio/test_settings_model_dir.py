"""Domyślny katalog modeli audio: <korzeń repo>/models, jawna zmienna ma pierwszeństwo."""

from __future__ import annotations

from audio import settings as s


def test_default_dir_used_when_env_unset(tmp_path, monkeypatch) -> None:
    (tmp_path / "models").mkdir()
    monkeypatch.setattr(s, "REPO_ROOT", tmp_path)
    monkeypatch.delenv("ANON_AUDIO_MODEL_DIR", raising=False)
    assert s.AudioSettings.from_env().model_dir == str(tmp_path / "models")


def test_no_default_when_dir_missing(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(s, "REPO_ROOT", tmp_path)
    monkeypatch.delenv("ANON_AUDIO_MODEL_DIR", raising=False)
    assert s.AudioSettings.from_env().model_dir is None


def test_explicit_env_wins(tmp_path, monkeypatch) -> None:
    (tmp_path / "models").mkdir()
    monkeypatch.setattr(s, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("ANON_AUDIO_MODEL_DIR", "custom")
    assert s.AudioSettings.from_env().model_dir == "custom"
