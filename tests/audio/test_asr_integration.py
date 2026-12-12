"""Test z prawdziwym modelem. Pomijany bez modelu/próbek.

Ustaw: ANON_AUDIO_MODEL_DIR (pobrane modele), ANON_AUDIO_TEST_PL / ANON_AUDIO_TEST_EN
(ścieżki do krótkich WAV z mową zawierającą imię i numer telefonu).
"""

import os

import pytest

from audio import AudioModelError, AudioSettings, JobConfig, process_audio

CASES = [("pl", "ANON_AUDIO_TEST_PL"), ("en", "ANON_AUDIO_TEST_EN")]


@pytest.mark.slow
@pytest.mark.parametrize(("lang", "env"), CASES)
def test_real_asr(lang, env, tmp_path):
    sample = os.environ.get(env)
    if not sample or not os.path.exists(sample):
        pytest.skip(f"brak próbki ({env})")
    # model: ANON_AUDIO_MODEL albo domyślny dla profilu dev (base, patrz scripts/download_models.py)
    settings = AudioSettings(
        "dev",
        model=os.environ.get("ANON_AUDIO_MODEL") or None,
        model_dir=os.environ.get("ANON_AUDIO_MODEL_DIR"),
    )
    try:
        dets = process_audio(
            sample, str(tmp_path / "o.wav"), JobConfig(scope=["audio"], language=lang),
            settings=settings,
        )  # fmt: skip
    except AudioModelError:
        pytest.skip("brak modelu na dysku")
    assert {d.label for d in dets} & {"name", "phone"}
    assert all(d.type == "speech_pii" and d.start_ms < d.end_ms for d in dets)
