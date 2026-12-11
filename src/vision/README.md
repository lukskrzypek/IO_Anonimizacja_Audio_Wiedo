# Moduł `vision` (detekcja twarzy i tablic, A2.2 część 1)

`src/vision/detectors.py`: interfejs `Detector` (`detect(frame_bgr, t_ms) -> list[Detection]`, ramka 0–1),
`YuNetFaceDetector` (YuNet, ONNX) i `YoloxPlateDetector` (YOLOX-s, ONNX; **atrapa** zwracająca `[]` z ostrzeżeniem
`ATRAPA`, dopóki nie ma `models/plates_yolox_s.onnx`). Fabryka: `build_detectors()` (profil z `APP_PROFILE`).
Progi i ścieżki: sekcja `vision` w `config/profiles.yaml`.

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
