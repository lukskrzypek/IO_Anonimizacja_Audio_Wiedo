# Moduł `audio`

ASR (faster-whisper, PL/EN, czasy słów) -> wykrywanie danych osobowych (imię i nazwisko, telefon,
e-mail, PESEL, adres) -> wyciszanie z miękkimi krawędziami. Działa offline.

```python
from audio import process_audio, extract_original_segments, apply_detections

dets = process_audio("in.wav", "out.wav", config)  # kontrakt §3
orig = extract_original_segments("in.wav", dets)  # det_id -> WAV PCM16 z oryginałem
apply_detections("in.wav", "out.wav", dets_po_korekcie)  # ponowne wyciszenie po review
```

## Konfiguracja (`AudioSettings` lub zmienne `ANON_AUDIO_*`)
`PROFILE` (dev: base/CPU/int8, gpu: small/CUDA/fp16), `MODEL` (tiny|base|small|medium; inna nazwa tylko z `MODEL_DIR`),
`DEVICE`, `COMPUTE_TYPE`, `MODEL_DIR`, `MARGIN_MS` (150), `FADE_MS` (20). CUDA zawsze z fallbackiem
na CPU (brak sterownika, brak VRAM). Gdy `ANON_AUDIO_MODEL_DIR` nie jest ustawiona, używany jest
`<korzeń repo>/models` (jeśli katalog istnieje); jawna zmienna ma pierwszeństwo.
Modele pobierz raz: `python scripts/download_models.py --profile dev`.

## Założenia
- `Detection.start_ms/end_ms` to zakres faktycznie wyciszony (słowa + margines), id `det_a0001`
  (prefiks `a`, by nie kolidowało z id z wideo przy `save_mapping`), `type="speech_pii"`.
- Format wyjścia = format wejścia. WAV czytamy i zapisujemy przez bibliotekę standardową (`wave`, PCM16).
  MP3 idzie przez FFmpeg (`core.media`): tymczasowy WAV i z powrotem. Bez wykryć plik jest kopiowany bajt w bajt.
  Po wyciszeniu MP3 bitrate jest domyślny dla `libmp3lame` (nie zachowujemy bitrate źródła).
- `voice_mode="modify"` zgłasza błąd `voice_mode_unavailable` (zmiana głosu jest w tygodniu 5). Wyciszenie PII działa przy `mute`.
- Transkrypcja nie jest logowana ani zapisywana; log zawiera tylko czasy i liczby.
- Ograniczenia detektora: komentarz na początku `pii.py`.

## Narzędzia
`scripts/eval_wer.py REF HYP`, `scripts/bench_audio.py plik.wav` (czasy i RTF),
testy: `python -m pytest tests/audio -q` (z prawdziwym ASR: `tests/audio/test_asr_integration.py`).
