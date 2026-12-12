"""scripts/make_speech_samples.py: czasy z liczby próbek, spójność adnotacji (bez syntezy TTS)."""

import json
import wave
from pathlib import Path

import make_speech_samples as ms
import numpy as np
import pytest
from eval_audio_pii import sentence_of


def test_assemble_times_come_from_sample_counts():
    clips = [np.ones(16000, dtype="<i2"), np.ones(8000, dtype="<i2"), np.ones(4000, dtype="<i2")]
    pcm, spans = ms.assemble(clips)
    assert spans == [(0, 1000), (1500, 2000), (2500, 2750)]
    assert pcm.size == 16000 + 8000 + 8000 + 4000 + 8000  # 3 klipy + 2 przerwy po 0,5 s
    assert not pcm[16000:24000].any()  # cisza między zdaniami


def test_annotation_marks_pii_sentences():
    sents = ms.LANGS["pl"]["sentences"]
    spans = [(i * 1000, i * 1000 + 500) for i in range(len(sents))]
    ann = ms.build_annotation("pl", "v", sents, spans, 99)
    assert ann["synthetic"] is True and "FR-07" in ann["note"]
    assert any(s["has_pii"] for s in ann["sentences"])
    assert ann["reference_text"] == " ".join(s.text for s in sents)


@pytest.mark.parametrize("lang", ["pl", "en"])
def test_generated_annotation_matches_wav_if_present(lang):
    wav = ms.SAMPLES / f"speech_{lang}.wav"
    ann = ms.ANNOTATIONS / f"speech_{lang}.json"
    if not wav.exists() or not ann.exists():
        pytest.skip("uruchom scripts/make_speech_samples.py")
    data = json.loads(Path(ann).read_text(encoding="utf-8"))
    with wave.open(str(wav), "rb") as w:
        assert data["duration_ms"] == round(w.getnframes() * 1000 / w.getframerate())
    sents = data["sentences"]
    assert all(
        b["start_ms"] - a["end_ms"] == ms.GAP_MS for a, b in zip(sents, sents[1:], strict=False)
    )
    assert sents[-1]["end_ms"] == data["duration_ms"]


def test_sentence_of_picks_containing_or_nearest():
    sents = [
        {"index": 0, "start_ms": 0, "end_ms": 1000},
        {"index": 1, "start_ms": 1500, "end_ms": 2500},
    ]
    assert sentence_of(sents, 500) == 0
    assert sentence_of(sents, 1400) == 1
    assert sentence_of(sents, 1200) == 0
