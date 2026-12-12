import logging
import wave

import numpy as np
import pytest

from audio import (
    AudioSettings,
    Detection,
    JobConfig,
    ValidationError,
    apply_detections,
    extract_original_segments,
    process_audio,
    process_audio_timed,
)
from audio.audio_io import ms_to_sample, probe

from .conftest import ScriptedTranscriber, make_detection, make_wav, read_wav, sentence

TEXT = "Nazywam się Jan Kowalski, mój numer to 600 123 456"


@pytest.fixture
def wav20(tmp_path):
    return make_wav(tmp_path / "in.wav", 20.0)


def run(path, tmp_path, cfg, settings, text=TEXT, **kw):
    out = tmp_path / "out.wav"
    tr = ScriptedTranscriber(sentence(text, 2000))
    dets = process_audio(str(path), str(out), cfg, settings=settings, transcriber=tr, **kw)
    return dets, out, tr


def test_contract_example(wav20, tmp_path, cfg, settings):
    dets, out, tr = run(wav20, tmp_path, cfg, settings)
    assert [(d.type, d.label) for d in dets] == [("speech_pii", "name"), ("speech_pii", "phone")]
    assert tr.language == "pl" and tr.last_audio_shape == (20 * 16000,)
    for d in dets:
        assert isinstance(d, Detection)
        assert d.bbox is None and d.track_id is None and d.status == "auto"
        assert d.id.startswith("det_a") and 0 <= d.start_ms < d.end_ms <= 20000
        assert 0 < d.confidence <= 1
    # "Jan Kowalski," to słowa o indeksach 2 i 3 (po 400 ms, słowo trwa 350 ms), margines 150 ms
    assert dets[0].start_ms == 2000 + 2 * 400 - 150
    assert dets[0].end_ms == 2000 + 3 * 400 + 350 + 150


def test_muting_with_margin_and_fade(wav20, tmp_path, cfg, settings):
    dets, out, _ = run(wav20, tmp_path, cfg, settings)
    orig, sr = read_wav(wav20)
    res, sr2 = read_wav(out)
    assert sr2 == sr and res.shape == orig.shape
    f = ms_to_sample(settings.fade_ms, sr)
    mask = np.zeros(len(orig), bool)
    for d in dets:
        s, e = ms_to_sample(d.start_ms, sr), ms_to_sample(d.end_ms, sr)
        assert np.abs(res[s:e]).max() == 0  # cisza w całym zakresie (z marginesem)
        mask[max(0, s - f) : e + f] = True
        # fade: opada monotonicznie do zera tuż przed zakresem i narasta tuż po nim
        before = res[s - f : s, 0].astype(float)
        after = res[e : e + f, 0].astype(float)
        assert np.abs(before).max() > 0 and abs(before[-1]) < 0.02 * 32767  # opada do zera
        assert np.abs(after).max() > 0 and abs(after[0]) < 0.02 * 32767  # narasta od zera
        # obwiednia nie przekracza oryginału (fade tylko tłumi)
        assert (np.abs(before) <= np.abs(orig[s - f : s, 0]) + 2).all()
    # poza strefami fade: dane bez zmian (tolerancja kwantyzacji PCM16)
    assert np.abs(res[~mask].astype(int) - orig[~mask].astype(int)).max() <= 2


def test_margin_is_configurable(wav20, tmp_path, cfg):
    d150, _, _ = run(wav20, tmp_path, cfg, AudioSettings(margin_ms=150))
    d300, _, _ = run(wav20, tmp_path, cfg, AudioSettings(margin_ms=300))
    assert d150[0].start_ms - d300[0].start_ms == 150
    assert d300[0].end_ms - d150[0].end_ms == 150


def test_stereo_44k(tmp_path, cfg, settings):
    p = make_wav(tmp_path / "st.wav", 12.0, sr=44100, channels=2)
    dets, out, tr = run(p, tmp_path, cfg, settings)
    orig, sr = read_wav(p)
    res, sr2 = read_wav(out)
    assert (sr2, res.shape) == (44100, orig.shape) and tr.last_audio_shape == (12 * 16000,)
    d = dets[0]
    s, e = ms_to_sample(d.start_ms, sr), ms_to_sample(d.end_ms, sr)
    assert np.abs(res[s:e]).max() == 0 and np.abs(orig[s:e]).max() > 0


def test_english_config_passes_language(wav20, tmp_path, settings):
    cfg = JobConfig(scope=["audio"], language="en")
    dets, _, tr = run(
        wav20, tmp_path, cfg, settings, "My name is John Smith call me on 555 123 4567"
    )
    assert tr.language == "en" and [d.label for d in dets] == ["name", "phone"]


def test_no_detections_copies_file(wav20, tmp_path, cfg, settings):
    dets, out, _ = run(wav20, tmp_path, cfg, settings, "Dzisiaj jest ładna pogoda")
    assert dets == [] and out.read_bytes() == wav20.read_bytes()


def test_scope_without_audio_skips_asr(wav20, tmp_path, settings):
    cfg = JobConfig(scope=["face"], language="pl")
    dets, out, tr = run(wav20, tmp_path, cfg, settings)
    assert dets == [] and tr.calls == 0 and out.read_bytes() == wav20.read_bytes()


def test_dict_config_accepted(wav20, tmp_path, settings):
    dets, _, _ = run(wav20, tmp_path, {"scope": ["audio"], "language": "pl"}, settings)
    assert len(dets) == 2


def test_validation_errors(tmp_path, cfg, settings):
    bad = tmp_path / "x.ogg"
    bad.write_bytes(b"abc")
    with pytest.raises(ValidationError) as e:
        process_audio(str(bad), str(tmp_path / "o.ogg"), cfg, settings=settings)
    assert e.value.code == "unsupported_format"
    broken = tmp_path / "broken.wav"
    broken.write_bytes(b"to nie jest audio")
    with pytest.raises(ValidationError) as e:
        process_audio(str(broken), str(tmp_path / "o.wav"), cfg, settings=settings)
    assert e.value.code == "corrupt_audio"
    ok = make_wav(tmp_path / "ok.wav", 1.0)
    with pytest.raises(ValidationError) as e:
        process_audio(
            str(ok),
            str(tmp_path / "o.wav"),
            {"scope": ["audio"], "language": "de"},
            settings=settings,
        )
    assert e.value.code == "bad_language"


@pytest.mark.slow
def test_too_long(tmp_path, cfg, settings):
    p = make_wav(tmp_path / "long.wav", 31 * 60, sr=8000)
    with pytest.raises(ValidationError) as e:
        process_audio(str(p), str(tmp_path / "o.wav"), cfg, settings=settings)
    assert e.value.code == "too_long" and "30 minut" in e.value.message_pl


def test_extract_original_segments_matches_input(wav20, tmp_path, cfg, settings):
    dets, _, _ = run(wav20, tmp_path, cfg, settings)
    segs = extract_original_segments(str(wav20), dets)
    orig, sr = read_wav(wav20)
    assert set(segs) == {d.id for d in dets}
    for d in dets:
        seg, sr2 = read_wav(segs[d.id])
        s, e = ms_to_sample(d.start_ms, sr), ms_to_sample(d.end_ms, sr)
        assert sr2 == sr and len(seg) == e - s
        assert np.abs(seg.astype(int) - orig[s:e].astype(int)).max() <= 2


def test_extract_ignores_other_types_and_handles_overlap(wav20):
    dets = [
        make_detection("det_a0001", "speech_pii", 1000, 3000, label="name"),
        make_detection("det_a0002", "speech_pii", 2000, 4000, label="phone"),
        make_detection("det_0001", "face", 0, 1000, bbox=(0.0, 0.0, 1.0, 1.0)),
    ]
    segs = extract_original_segments(str(wav20), dets)
    assert set(segs) == {"det_a0001", "det_a0002"}
    assert all(len(read_wav(b)[0]) == 2 * 16000 for b in segs.values())


def test_apply_detections_skips_rejected(wav20, tmp_path, settings):
    dets = [
        make_detection("det_a0001", "speech_pii", 1000, 2000, label="name"),
        make_detection("det_a0002", "speech_pii", 5000, 6000, label="phone", status="rejected"),
        make_detection("det_a0003", "speech_pii", 8000, 9000, label="email", status="manual"),
    ]
    out = tmp_path / "re.wav"
    apply_detections(str(wav20), str(out), dets, settings)
    res, sr = read_wav(out)
    assert np.abs(res[16000:32000]).max() == 0
    assert np.abs(res[5 * sr : 6 * sr]).max() > 0
    assert np.abs(res[8 * sr : 9 * sr]).max() == 0


def test_detection_at_file_edges(tmp_path, settings, cfg):
    p = make_wav(tmp_path / "e.wav", 3.0)
    out = tmp_path / "o.wav"
    words = sentence("mój numer 600 123 456", 0, per_word_ms=500, gap_ms=0)
    dets = process_audio(
        str(p), str(out), cfg, settings=settings, transcriber=ScriptedTranscriber(words)
    )
    assert dets[0].start_ms >= 0 and dets[-1].end_ms <= 3000
    res, _ = read_wav(out)
    assert len(res) == 3 * 16000


@pytest.mark.slow
def test_mp3_roundtrip(tmp_path, cfg, settings):
    import shutil

    if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
        pytest.skip("brak ffmpeg/ffprobe")
    from core.media import mux

    sr = 44100
    wav = make_wav(tmp_path / "src.wav", 10.0, sr=sr, channels=1)
    mp3 = tmp_path / "in.mp3"
    mux(None, wav, mp3, container="mp3")
    out = tmp_path / "out.mp3"
    tr = ScriptedTranscriber(sentence(TEXT, 2000))
    dets = process_audio(str(mp3), str(out), cfg, settings=settings, transcriber=tr)
    info_in, info_out = probe(str(mp3)), probe(str(out))
    assert info_out.fmt == "mp3" and info_out.sample_rate == sr and info_out.channels == 1
    assert abs(info_out.duration_s - info_in.duration_s) < 0.15
    assert len(dets) == 2
    from audio.audio_io import iter_frames

    res = np.concatenate(list(iter_frames(str(out))), axis=1)[0]
    d = dets[1]
    mid = slice(ms_to_sample(d.start_ms + 100, sr), ms_to_sample(d.end_ms - 100, sr))
    assert np.abs(res[mid]).max() < 0.02  # MP3 stratny: niemal cisza
    assert np.abs(res[: sr // 2]).max() > 0.3  # reszta zachowana


def test_stats_and_no_transcript_in_logs(wav20, tmp_path, cfg, settings, caplog):
    caplog.set_level(logging.DEBUG)
    out = tmp_path / "o.wav"
    tr = ScriptedTranscriber(sentence(TEXT, 2000))
    dets, stats = process_audio_timed(str(wav20), str(out), cfg, settings=settings, transcriber=tr)
    assert stats.detections == 2 and stats.audio_s == pytest.approx(20.0, abs=0.01)
    assert stats.rtf > 0 and "rtf=" in stats.line()
    log_text = " ".join(r.getMessage() for r in caplog.records)
    for secret in ("Kowalski", "600", "Jan"):
        assert secret not in log_text
    assert "audio processed" in log_text


def test_output_wav_is_valid(wav20, tmp_path, cfg, settings):
    _, out, _ = run(wav20, tmp_path, cfg, settings)
    with wave.open(str(out), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000)
