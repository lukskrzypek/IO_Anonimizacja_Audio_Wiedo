import numpy as np
import pytest

from audio import AudioConfigError, AudioModelError, AudioSettings, FasterWhisperTranscriber
from audio import settings as st


def test_profile_defaults():
    dev, gpu = AudioSettings("dev").resolved(), AudioSettings("gpu").resolved()
    assert (dev.model, dev.device, dev.compute_type) == ("base", "cpu", "int8")
    assert (gpu.model, gpu.device, gpu.compute_type) == ("small", "cuda", "float16")
    assert dev.margin_ms == 150 and dev.fade_ms == 20


def test_model_limit():
    with pytest.raises(AudioConfigError):
        AudioSettings("gpu", model="large-v3").resolved()
    assert AudioSettings("gpu", model="medium").resolved().model == "medium"
    with pytest.raises(AudioConfigError):
        AudioSettings("nieznany").resolved()


def test_env_override(monkeypatch):
    monkeypatch.setenv("ANON_AUDIO_PROFILE", "gpu")
    monkeypatch.setenv("ANON_AUDIO_MODEL", "medium")
    monkeypatch.setenv("ANON_AUDIO_MARGIN_MS", "200")
    s = AudioSettings.from_env().resolved()
    assert (s.profile, s.model, s.margin_ms) == ("gpu", "medium", 200)


def test_cuda_fallback_to_cpu(monkeypatch):
    monkeypatch.setattr(st, "cuda_available", lambda: False)
    assert st.effective_device(AudioSettings("gpu")) == ("cpu", "int8")
    monkeypatch.setattr(st, "cuda_available", lambda: True)
    assert st.effective_device(AudioSettings("gpu")) == ("cuda", "float16")
    assert st.effective_device(AudioSettings("dev")) == ("cpu", "int8")


def test_rejects_two_nonexistent_models(tmp_path):
    with pytest.raises(AudioConfigError):
        AudioSettings(model="no-such-model").resolved()
    missing = tmp_path / "missing-weights"
    with pytest.raises(AudioConfigError):
        AudioSettings(model=str(missing)).resolved()


def test_existing_path_is_not_a_model_without_model_dir(tmp_path):
    present = tmp_path / "weights"
    present.mkdir()
    with pytest.raises(AudioConfigError):
        AudioSettings(model=str(present)).resolved()


def test_model_dir_accepts_name_outside_allow_list(tmp_path):
    resolved = AudioSettings(model="custom-local", model_dir=str(tmp_path)).resolved()
    assert resolved.model == str(tmp_path / "custom-local")
    assert AudioSettings(model="medium", model_dir=str(tmp_path)).resolved().model == "medium"


def test_bad_margin_env_is_audio_config_error(monkeypatch):
    monkeypatch.setenv("ANON_AUDIO_MARGIN_MS", "nie-liczba")
    with pytest.raises(AudioConfigError):
        AudioSettings.from_env()
    monkeypatch.setenv("ANON_AUDIO_MARGIN_MS", "-5")
    with pytest.raises(AudioConfigError):
        AudioSettings.from_env()


@pytest.mark.slow
def test_missing_model_gives_clear_error_without_network(tmp_path):
    tr = FasterWhisperTranscriber(AudioSettings("dev", model_dir=str(tmp_path)))
    with pytest.raises(AudioModelError, match="download_models"):
        tr.transcribe(np.zeros(16000, dtype=np.float32), "pl")
