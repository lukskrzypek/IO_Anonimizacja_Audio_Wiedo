# Moduł `audio`

ASR (faster-whisper, PL/EN, czasy słów) -> wykrywanie danych osobowych (imię i nazwisko, telefon,
e-mail, PESEL, adres) -> wyciszanie z miękkimi krawędziami. Działa offline.

```python
from audio import process_audio, extract_original_segments, apply_detections
dets = process_audio("in.wav", "out.wav", config)            # kontrakt §3
orig = extract_original_segments("in.wav", dets)             # det_id -> WAV PCM16 z oryginałem
apply_detections("in.wav", "out.wav", dets_po_korekcie)      # ponowne wyciszenie po review
```

## Konfiguracja (`AudioSettings` lub zmienne `ANON_AUDIO_*`)
`PROFILE` (dev: base/CPU/int8, gpu: small/CUDA/fp16), `MODEL` (tiny|base|small|medium albo ścieżka),
`DEVICE`, `COMPUTE_TYPE`, `MODEL_DIR`, `MARGIN_MS` (150), `FADE_MS` (20). CUDA zawsze z fallbackiem
na CPU (brak sterownika, brak VRAM). Modele pobierz raz: `python scripts/download_models.py base small`.

## Założenia
- `Detection.start_ms/end_ms` to zakres faktycznie wyciszony (słowa + margines), id `det_a0001`
  (prefiks `a`, by nie kolidowało z id z wideo przy `save_mapping`), `type="speech_pii"`.
- Format wyjścia = format wejścia (WAV zawsze PCM16). Bez wykryć plik jest kopiowany bajt w bajt.
- `voice_mode="modify"` nie jest tu obsługiwane (tylko wyciszenie PII), ostrzeżenie w logu.
- Transkrypcja nie jest logowana ani zapisywana; log zawiera tylko czasy i liczby.
- Ograniczenia detektora: komentarz na początku `pii.py`.

## Narzędzia
`scripts/eval_wer.py REF HYP`, `scripts/bench_audio.py plik.wav` (czasy i RTF),
testy: `python -m pytest tests/audio -q` (z prawdziwym ASR: `tests/audio/test_asr_integration.py`).

# Modu� `vision` (detekcja twarzy i tablic, A2.2 cz�� 1)

`src/vision/detectors.py`: interfejs `Detector` (`detect(frame_bgr, t_ms) -> list[Detection]`, ramka 0�1),
`YuNetFaceDetector` (YuNet, ONNX) i `YoloxPlateDetector` (YOLOX-s, ONNX; **atrapa** zwracaj�ca `[]` z ostrze�eniem
`ATRAPA`, dop�ki nie ma `models/plates_yolox_s.onnx`). Fabryka: `build_detectors()` (profil z `APP_PROFILE`).
Progi i �cie�ki: sekcja `vision` w `config/profiles.yaml`.

Instalacja: `pip install -e ".[dev,vision]"`. Wagi YuNet (232 589 B, SHA-256 w `docs/decyzje.md`) pobierz z OpenCV Zoo
do `models/face_detection_yunet_2023mar.onnx`.
Sprawdzone: `python -m pytest tests/vision -q`.
**Niesprawdzone:** `scripts/run_detectors.py` na prawdziwym nagraniu, `scripts/prepare_plates_dataset.py`
i `scripts/train_plates.py` (napisane, nieuruchamiane; to etap z GPU).

## Maskowanie (A2.3)

`src/vision/masking.py` (`apply_masks`, tryby `pixelate`/`blur`), `src/vision/video.py` (`process_video`, `detect_video`,
`mask_video`, `register()`). Użycie w pipeline: `from vision import video; video.register()`, potem `run_pipeline(...)`
(zakres `face` = twarze i tablice). Ustawienia: sekcja `vision` w `config/profiles.yaml` (`mask_*`, `hold_ms`,
`detect_every_n_frames`, `video_encoder`). Wymaga ffmpeg na PATH. Sprawdzone: `python -m pytest tests/vision -q`
(z ffmpeg na PATH).

## Benchmark GPU/CPU (A2.4)

`python scripts/bench_gpu.py --samples 720p --profile dev` (CPU, sprawdzone). Na karcie: `pip install nvidia-ml-py faster-whisper`,
potem `python scripts/bench_gpu.py --profile gpu --samples 1080p 4k` (**niesprawdzone**, brak GPU). Wynik: `reports/bench_gpu.json`
i tabela do „Pomiary" w `STATUS.md`. Bez CUDA/pynvml skrypt wykonuje tylko pomiary CPU.
