# Moduł `vision` (detekcja twarzy i tablic, A2.2 część 1)

`src/vision/detectors.py`: interfejs `Detector` (`detect(frame_bgr, t_ms) -> list[Detection]`, ramka 0–1),
`YuNetFaceDetector` (YuNet, ONNX, plik `2023mar` o stałym wejściu 640×640; klatki o dłuższym boku
≥ 1920 px są dodatkowo kafelkowane) i `YoloxPlateDetector` (YOLOX-s, ONNX; **atrapa** zwracająca `[]`
z ostrzeżeniem `ATRAPA`, dopóki nie ma `models/plates_yolox_s.onnx`). Fabryka: `build_detectors()`
(profil z `APP_PROFILE`). Progi i ścieżki: sekcja `vision` w `config/profiles.yaml`.
Zakres `face` to twarze i tablice (CONTRACTS v0.3 pkt g).

Instalacja: `pip install -e ".[dev,vision]"`. Wagi YuNet (232 589 B, SHA-256 w `docs/decyzje.md`) pobierz z OpenCV Zoo
do `models/face_detection_yunet_2023mar.onnx`.
Sprawdzone: `python -m pytest tests/vision -q`.
**Niesprawdzone:** `scripts/run_detectors.py` na prawdziwym nagraniu, `scripts/prepare_plates_dataset.py`
i `scripts/train_plates.py` (napisane, nieuruchamiane; to etap z GPU).

## Maskowanie (A2.3)

`src/vision/masking.py` (`apply_masks`, tryby `pixelate`/`blur`), `src/vision/video.py` (`process_video`, `detect_video`,
`mask_video`, `register()`). Użycie w pipeline: `from vision import video; video.register()`, potem `run_pipeline(...)`
(zakres `face` = twarze i tablice). Rejestrację przy starcie robi `core.bootstrap.register_all`
(także `python -m core.pipeline`). Ustawienia: sekcja `vision` w `config/profiles.yaml` (`mask_*`, `hold_ms`,
`detect_every_n_frames`, `video_encoder`, `face_tiling`). H.265 na wejściu jest kodowane z powrotem do H.265
(`libx265`), gdy build FFmpeg ma ten koder. `h264_nvenc` jest wybierany tylko po udanej próbie jednej klatki;
inaczej zostaje `libx264`. NVENC jest **niesprawdzone na GPU**. Wymaga ffmpeg na PATH.
Sprawdzone: `python -m pytest tests/vision -q` (z ffmpeg na PATH).

## Benchmark GPU/CPU (A2.4)

`python scripts/bench_gpu.py --samples 720p --profile dev` (CPU, sprawdzone). Na karcie: `pip install nvidia-ml-py faster-whisper`,
potem `python scripts/bench_gpu.py --profile gpu --samples 1080p 4k` (**niesprawdzone**, brak GPU). Wynik: `reports/bench_gpu.json`
i tabela do „Pomiary" w `STATUS.md`. Bez CUDA/pynvml skrypt wykonuje tylko pomiary CPU.
