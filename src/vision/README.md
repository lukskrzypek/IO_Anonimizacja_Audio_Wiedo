# Moduł `vision` (detekcja twarzy i tablic, A2.2 część 1)

`src/vision/detectors.py`: interfejs `Detector` (`detect(frame_bgr, t_ms) -> list[Detection]`, ramka 0–1),
`YuNetFaceDetector` (YuNet, ONNX, plik `2023mar` o stałym wejściu 640×640; klatki o dłuższym boku
≥ 1920 px są dodatkowo kafelkowane) i `PlateDetector` (YOLOv9 z pakietu `open-image-models`, extra `plates`; **atrapa** zwracająca `[]`
z ostrzeżeniem `ATRAPA`, gdy brak wag z `plate_model_path` albo pakietu; wagi: `scripts/download_models.py`). Fabryka: `build_detectors()`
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
`detect_every_n_frames`, `video_encoder`, `face_tiles`, `plate_tiles`). H.265 na wejściu jest kodowane z powrotem do H.265
(`libx265`), gdy build FFmpeg ma ten koder. `h264_nvenc` jest wybierany tylko po udanej próbie jednej klatki;
inaczej zostaje `libx264`. NVENC jest **niesprawdzone na GPU**. Wymaga ffmpeg na PATH.
Sprawdzone: `python -m pytest tests/vision -q` (z ffmpeg na PATH).

## Benchmark GPU/CPU (A2.4)

`python scripts/bench_gpu.py --samples 720p --profile dev` (CPU, sprawdzone). Na karcie: `pip install nvidia-ml-py faster-whisper`,
potem `python scripts/bench_gpu.py --profile gpu --samples 1080p 4k` (**niesprawdzone**, brak GPU). Wynik: `reports/bench_gpu.json`
i tabela do „Pomiary" w `STATUS.md`. Bez CUDA/pynvml skrypt wykonuje tylko pomiary CPU.

## Tekst w kadrze (A3.1, zakres `txt`)

`DbTextDetector` w `detectors.py`: PP-OCRv3 DB (`opencv_zoo`, ONNX Runtime), sam detektor bloków, bez odczytu
treści (`Detection.label` zawsze `None`, w logach brak treści). Mapa DB, kontury i rozszerzenie
(`text_unclip_ratio`) w `db_postprocess`; klatki o dłuższym boku >= `text_tiling_min_side` idą też w kafelkach.
Bez pliku modelu to atrapa (`ATRAPA detektora tekstu`), a ostrzeżenie `txt_inactive` znika dopiero, gdy sonda
`text_weights_ready` (rejestrowana w `video.register`) załaduje model. Harmonogram w `detect_video`: tekst co
`text_detect_every_n_frames` klatek i przy cięciu sceny (`scene.py`, `scene_change_*`); cięcie kończy odcinki
tekstu przed cięciem. Model: `python scripts/download_models.py --profile dev`. Testy: `python -m pytest
tests/vision/test_text.py -q` (szybkie) i `-m slow` (klipy drawtext, wymaga ffmpeg i modelu).
Znane ograniczenie: bez śledzenia (tyg. 5) ramka odcinka to suma ramek z próbek, więc maska bywa większa od napisu.

## Kafelkowanie (twarze i tablice)

`face_tiles` i `plate_tiles` w sekcji `vision` (pola: `enabled`, `size` 640, `overlap` 0,25, `global_pass`,
`nms_iou`, `max_tiles_per_frame`, `min_width`, `full_every_n_frames`, `containment`). Profil `gpu`: tablice
zawsze, twarze od szerokości 1280 px; `dev`: wyłączone (testy włączają jawnie). Obrazy statyczne zawsze
dostają pełne kafelkowanie. W wideo pełne kafelkowanie jest co `full_every_n_frames` przebiegów detektora,
w klatkach pośrednich działa przebieg globalny, a ramki z ostatniej pełnej klatki są przenoszone
(`vision.tiling.propagate_detections`; tydzień 5 podmieni to na śledzenie). Przekroczenie
`max_tiles_per_frame` zmniejsza zakładkę, a potem powiększa kafelki (obszar nigdy nie jest pomijany) i ustawia
`detector.warnings` ⊇ `{"tiles_capped"}`.
