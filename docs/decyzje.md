# Decyzje techniczne

## Kontekst licencyjny

Projekt jest akademicki (praca zaliczeniowa): nie jest komercyjny i nie jest dystrybuowany poza zespół i prowadzącego.
Dlatego licencje GPL, AGPL i niekomercyjne (np. CC-BY-NC) są dopuszczalne, o ile **każda zależność, model i zbiór danych**
ma wpis (nazwa, wersja, licencja, źródło) w tym pliku albo w `THIRD_PARTY_LICENSES.md`.
Zakaz pozostaje dla kodu bez licencji i dla kopiowania cudzego kodu bez atrybucji.
Przy publikacji repozytorium lub dystrybucji produktu licencje trzeba ocenić od nowa.
Wcześniejsze wpisy poniżej, które odrzucają coś „przez licencję komercyjną" (SCRFD, YOLO/Ultralytics, PyAV), są zapisem historycznym.
Zob. też sekcje: „PyAV (`av`): zaakceptowane" i „Wagi YuNet i COCO".

## PyAV (`av`): zaakceptowane (projekt akademicki)

- `av` 19.0.2 to powiązania Pythona z bibliotekami FFmpeg (BSD-3-Clause).
- `faster-whisper` używa go do dekodowania plików audio; kod `src/audio` go nie importuje.
- Koło (wheel) zawiera GPL-owe kodeki (`libx264`/`libx265`).
- Decyzja: zaakceptowane w projekcie akademickim. Przy dystrybucji produktu wymaga to ponownej oceny.
  Wpis „Odrzucenie PyAV" niżej jest historyczny.

## Wagi YuNet i COCO (notatka licencyjna)

- YuNet (`face_detection_yunet_2023mar.onnx`): kod i plik w `opencv_zoo` na MIT; model trenowany na WIDER FACE (CC-BY-NC-ND). Użycie niekomercyjne jest w porządku w projekcie akademickim.
- YOLOX-s: kod Apache-2.0; wagi wstępne COCO (licencja zbioru: obrazy Flickr, adnotacje CC-BY 4.0) niepotwierdzone co do szczegółów. Wagi nie są jeszcze pobierane.
- Przy dystrybucji produktu ocenić od nowa (zwłaszcza WIDER FACE NC-ND).

## 2026-12-01 · FFmpeg jako proces i rejestr modułów

- FFmpeg i ffprobe są wołane przez `subprocess`, bez wiązania biblioteki z procesem Pythona.
  Licencja FFmpeg (LGPL albo GPL) zależy od konkretnego builda i nie wchodzi do zależności pip.
- Moduły `vision` i `audio` podpinane są przez rejestr w `src/core/registry.py`
  (sygnatury z CONTRACTS.md, sekcje 3 i 4). `pipeline` nie importuje tych pakietów,
  więc podmiana atrapy nie wymaga zmian w rdzeniu.
- Atrapa wideo nie przekodowuje obrazu (`-c:v copy`). Kodowanie obrazu (NVENC albo libx264,
  zależnie od profilu) dojdzie razem z prawdziwym modułem wideo.

## 2026-12-01 · Extra `gpu`: ONNX Runtime

- Zależność opcjonalna `onnxruntime-gpu` (extra `[gpu]` w `pyproject.toml`) jest środowiskiem
  pod detektory z tygodnia 2. Samych modeli jeszcze nie wybrano i skrypt ich nie pobiera.
- Licencja pakietu: MIT. Wariant CPU zostaje poza obowiązkowymi zależnościami, żeby laptop
  bez CUDA nie ściągał stosu GPU przy `pip install -e ".[dev]"`.

## 2026-12-11 · A2.1 Wybór modeli detekcji twarzy i tablic (propozycja, nic nie pobrano)

Wartości FPS to **szacunki z dokumentacji i doświadczeń publicznych, niezmierzone u nas**
(wejście ~640 px dłuższy bok; 1 wątek CPU laptopa / RTX 3060 Ti przez ONNX Runtime CUDA).
Licencję wag i zbioru treningowego trzeba potwierdzić przy pobraniu (licencja kodu to nie zawsze licencja wag).

### Twarze
| Model | Licencja | Rozmiar ONNX | FPS CPU / 3060 Ti (szac.) | Skąd | Uwagi |
|---|---|---|---|---|---|
| **YuNet** (OpenCV Zoo) | MIT | ~0,2 MB | 40–100 / >300 | github.com/opencv/opencv_zoo (models/face_detection_yunet) | **rekomendowany**; lekki, dobry na twarze średnie i duże, słabszy na bardzo małych/profilowych |
| UltraFace (Linzaer) | MIT | 1–2 MB | 50–100 / >300 | github.com/Linzaer/Ultra-Light-Fast-Generic-Face-Detector-1MB | słabszy od YuNet, zapas |
| RetinaFace (biubug6, MobileNet0.25/ResNet50) | MIT (kod), wagi do sprawdzenia | 2 / 100 MB | 15–30 / 150 (ResNet: 5 / 60) | github.com/biubug6/Pytorch_Retinaface | wariant „gpu" dla małych twarzy |
| SCRFD (InsightFace) | kod MIT, **wagi tylko do badań (non-commercial)** | 3–17 MB | 20–60 / 200+ | github.com/deepinsight/insightface | **odrzucony** przez licencję wag |
| YOLOv8-face / YOLOv5-face (Ultralytics) | AGPL-3.0 | 6–50 MB | 10–25 / 150+ | różne forki | **odrzucony** (AGPL, produkt komercyjny) |
| MediaPipe BlazeFace | Apache-2.0 | ~0,2 MB (tflite) | 60+ / n.d. | google-ai-edge/mediapipe | tflite, nie ONNX; krótki zasięg, zapas |

### Tablice rejestracyjne
| Model | Licencja | Rozmiar ONNX | FPS CPU / 3060 Ti (szac.) | Skąd | Uwagi |
|---|---|---|---|---|---|
| **open-image-models** (yolo-v9-t/s-license-plate, 384–608 px) | MIT (pakiet); **wagi i zbiór do potwierdzenia** | ~8–25 MB | 15–40 / 200+ | pip `open-image-models`, github.com/ankandrew/open-image-models | **rekomendowany do pierwszych prób** (gotowy ONNX) |
| YOLOX-s/tiny, dotrenowany u nas | Apache-2.0 | 20 / 40 MB | 8–25 / 150+ | github.com/Megvii-BaseDetection/YOLOX | **plan B**: gdy wagi powyżej nie spełnią 95%; wymaga zbioru z licencją pozwalającą na komercję |
| RT-DETR / D-FINE (np. wersje Apache) | Apache-2.0 | 80+ MB | 2–5 / 60–100 | repozytoria PaddleDetection / D-FINE | zapas dla profilu `gpu`, ciężki |
| YOLOv8/v11 license-plate (Ultralytics, HF) | AGPL-3.0 | 6–50 MB | 10–25 / 150+ | huggingface.co (różne) | **odrzucony** (AGPL) |
| YOLO-NAS | wagi na licencji niekomercyjnej | --- | --- | Deci/Super-Gradients | **odrzucony** |

### Rekomendacja
- Twarze: **YuNet** (domyślnie `dev` i `gpu`), RetinaFace-ResNet50 jako opcja `gpu` dla małych twarzy, jeśli YuNet nie osiągnie 97%.
- Tablice: **open-image-models (yolo-v9)** po weryfikacji licencji wag; plan B YOLOX dotrenowany.
- Sekwencyjne ładowanie modeli (8 GB VRAM); detekcja na obrazie skalowanym do ~1080p, maska na pełnej rozdzielczości.
- Providery ORT: `CUDAExecutionProvider` z fallbackiem `CPUExecutionProvider`, wybór z konfiguracji.

### Jak sprawdzić skuteczność na naszym zbiorze
1. Etykiety w `data/samples` (twarze, tablice) w formacie z `scripts/eval_detections.py` (IoU).
2. Dla każdego modelu: recall i precyzja przy IoU ≥ 0,5 i kilku progach pewności; osobno małe/duże obiekty, noc, ruch.
3. Cel: twarze recall ≥ 97%, tablice ≥ 95%; do tego FPS i VRAM w logu `perf` (profile `dev` i `gpu`).
4. Wyniki wpisać do `STATUS.md`, sekcja Pomiary.

## 2026-12-11 · A2.2 Decyzja: YuNet zatwierdzony; tablice: kolejność kandydatów (nic nie pobrano)

### Twarze: YuNet (zatwierdzony)
- Kod i wagi w OpenCV Zoo: MIT.
- **Uwaga licencyjna:** YuNet był trenowany na zbiorze WIDER FACE, który ma licencję **CC-BY-NC-ND-4.0**
  (niekomercyjna, bez utworów zależnych). Licencja MIT dotyczy samych wag, ale status prawny wag
  wytrenowanych na danych niekomercyjnych jest niejasny. Ryzyko akceptujemy decyzją zespołu;
  przed dostarczeniem klientowi warto je zgłosić klientowi/prawnikowi. Mitygacja: dotrenowanie na własnym lub
  komercyjnie licencjonowanym zbiorze twarzy, jeśli klient tego zażąda.

### Tablice: odrzucone
- YOLOv9 WongKinYiu (GPL-3.0) i Ultralytics YOLO (AGPL-3.0): nie do dostarczenia klientowi.
- Wynika z tego, że gotowy `open-image-models` (yolo-v9) **wypada z listy**, dopóki nie sprawdzimy,
  czy ma jakiekolwiek inne pochodzenie niż GPL/AGPL. Domyślnie traktujemy go jako odrzucony.

### Kandydaci w kolejności (informacje z wiedzy ogólnej, **do weryfikacji na stronie repozytorium i w plikach wag**)
| # | Kandydat | Licencja kodu | Licencja wag | Gotowe wagi tablic? | Dotrenowanie |
|---|---|---|---|---|---|
| 1 | **MultimediaTechLab/YOLO** (YOLO-MIT, architektura klasy YOLOv9) | MIT | wagi COCO deklarowane jako MIT; do potwierdzenia w release i pliku LICENSE (repo reimplementuje architekturę, którą oryginalnie wydano na GPL, więc potwierdzić relicencję) | brak znanych | tak, od wag COCO; GPU 3060 Ti: ok. 4–10 h na 5–10 tys. obrazów (szac.) + ok. 1–2 dni na zebranie i konwersję danych + 1 dzień na eksport do ONNX i test |
| 2a | **RF-DETR** (Roboflow), warianty Nano/Small/Medium/Base/Large | Apache-2.0 | Apache-2.0 dla tych wariantów; **XL/2XL pod licencją Roboflow PML (nie używać)**; backbone DINOv2 Apache-2.0 | brak znanych (wagi COCO) | tak; transformer, mniej FPS na CPU; ok. 3–8 h na 3060 Ti dla Small/Base (szac.) |
| 2b | **YOLOX** (Megvii) tiny/s | Apache-2.0 | Apache-2.0 (wagi COCO) | brak | tak; ok. 3–6 h (szac.); eksport ONNX wspierany, najlżejszy na CPU |
| 2c | **PP-YOLOE** (PaddleDetection) | Apache-2.0 | Apache-2.0 | brak oficjalnych | tak; wymaga Paddle i konwersji `paddle2onnx`, cięższy łańcuch narzędzi |

Szacunki czasu zakładają: ok. 5–10 tys. obrazów z tablicami, rozdzielczość treningu 640, 50–100 epok.
Nie mierzyliśmy tego u nas.

### Dane do dotrenowania tablic (licencja zbioru)
| Zbiór | Licencja | Uwagi |
|---|---|---|
| Open Images V7 (klasa „Vehicle registration plate") | adnotacje CC-BY-4.0, obrazy głównie CC-BY-2.0 (zależnie od zdjęcia) | największa pewność komercyjna; tablice różnych krajów, ale mało obrazów 4K |
| CCPD | MIT (wg repozytorium; sprawdzić) | tylko chińskie tablice, mała przydatność dla PL/EN |
| Zbiory z Roboflow Universe | różne (często CC-BY-4.0, bywa niekomercyjna) | licencja każdego zbioru osobno, dodatkowo ryzyko zbiorów pochodnych z AGPL/GPL modeli |
| UFPR-ALPR, AOLP, inne akademickie | tylko badania | **odrzucone** |
| Własne zdjęcia/klatki z materiałów klienta, adnotowane (CVAT/Label Studio) | nasza | ok. 500–1000 obrazów, 1–2 dni pracy; najlepsza zgodność z docelowym materiałem |

### Rekomendacja robocza (do zatwierdzenia)
1. Zacząć od **YOLOX-s** lub **YOLO-MIT** z wagami COCO, dotrenować na Open Images (tablice) + własne ok. 500 klatek.
   Jeśli recall < 95% na naszym zbiorze, spróbować RF-DETR Small/Base.
2. Przed jakimkolwiek pobraniem: potwierdzić licencje (LICENSE repozytorium, plik wag, karta zbioru) i wpisać je tutaj.

## 2026-12-11 · A2.2 Decyzja: tablice = YOLOX-s; rezerwa RF-DETR; trzecia opcja YOLO-MIT

- Start: **YOLOX-s** (Apache-2.0). Rezerwa: **RF-DETR Small/Base** (Nano–Large, bez XL/2XL), gdy recall tablic
  na naszym zbiorze testowym < 95%. Trzecia opcja: YOLO-MIT (MultimediaTechLab/YOLO).
- Twarze: YuNet zatwierdzony. [PROBLEM] z licencją wag (WIDER FACE) zostaje otwarty do końca projektu.
- Przejście na RF-DETR: po dotrenowaniu YOLOX-s, pomiar `scripts/eval_detections.py` na zbiorze testowym (IoU 0,5):
  recall tablic < 0,95 przy precision ≥ 0,80 po strojeniu progu pewności → trenujemy RF-DETR Small, potem Base.

### Zasada: zbiór treningowy rozłączny ze testowym
- Do treningu tylko: Open Images V7 (klasa „Vehicle registration plate") oraz materiały, do których zespół ma prawo.
- **Nagrań klienta i zbioru testowego (`docs/zbior_testowy.md`, `data/samples/`) NIE używamy do treningu**
  (ani do strojenia progów na etapie treningu; progi stroimy na osobnym podzbiorze walidacyjnym Open Images).
- Skrypt `scripts/prepare_plates_dataset.py` nie czyta `data/samples/` i odrzuca takie ścieżki wyjściowe.

### Weryfikacja licencji (sprawdzone 2026-12-11 przez pobranie plików/stron; „potwierdzone" = widziane w źródle)
| Pozycja | Dosłowna nazwa licencji | Wersja / commit | Źródło | Stan |
|---|---|---|---|---|
| YOLOX, kod | `Apache License, Version 2.0` (plik LICENSE, GitHub SPDX: Apache-2.0; „Copyright (c) 2021-2022 Megvii Inc.") | commit `6ddff4824372906469a7fae2dc3206c7aa4bbaee` (main, 2025-06-08); ostatni release `0.3.0` (2022-04-22) | github.com/Megvii-BaseDetection/YOLOX/blob/main/LICENSE | **potwierdzone** |
| YOLOX-s, wagi COCO (`yolox_s.pth` 72 089 125 B, `yolox_s.onnx` 35 858 002 B) | **brak osobnej licencji wag**: README i release `0.1.1rc0` nie podają jej; wagi publikowane w repo na Apache-2.0 przez domniemanie | release `0.1.1rc0` | github.com/Megvii-BaseDetection/YOLOX/releases/tag/0.1.1rc0 | **niepotwierdzone** (do wyjaśnienia z Megvii/prawnikiem; ryzyko dziedziczenia z COCO) |
| Dane przedtreningowe wag YOLOX-s: COCO | adnotacje CC BY 4.0; obrazy: warunki Flickr (różne) | --- | cocodataset.org/#termsofuse | **niepotwierdzone** (nie otwierano karty COCO) |
| Open Images V7, adnotacje | `CC BY 4.0` („The annotations are licensed by Google LLC under CC BY 4.0 license") | V7 | storage.googleapis.com/openimages/web/factsfigures_v7.html | **potwierdzone** |
| Open Images V7, obrazy | „listed as having a CC BY 2.0 license", z zastrzeżeniem Google: „we make no representations or warranties regarding the license status of each image and you should verify the license for each image yourself"; licencja jest w kolumnie `License` pliku z metadanymi obrazów | V7 | j.w. oraz download_v7.html | **potwierdzone** (strona), ale licencję każdego obrazu trzeba filtrować w skrypcie (wymagana atrybucja CC BY) |
| Open Images V7, klasa | `Vehicle registration plate`, MID `/m/01jfm_` (lista boxable) | V7 | oidv7-class-descriptions-boxable.csv | **potwierdzone** |
| YuNet w OpenCV Zoo, `face_detection_yunet_2023mar.onnx` | `MIT License` („Copyright (c) 2020 Shiqi Yu"), plik `models/face_detection_yunet/LICENSE`; repo Zoo: Apache-2.0 | opencv_zoo commit `48b10fa505aeb51fbd127fc60a5c660040e823b7`; SHA-256 pliku `8F2383E4DD3CFBB4553EA8718107FC0423210DC964F9F4280604804ED2552FA4`, 232 589 B | github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet | **potwierdzone** |
| YuNet, repo treningowe libfacedetection.train | `BSD-3-Clause` (GitHub SPDX) | commit `dca340aa082c71081a68d17db8e58b33a58a914b` | github.com/ShiqiYu/libfacedetection.train | **potwierdzone**; **niezgodność**: Zoo mówi MIT, repo treningowe BSD-3-Clause (obie liberalne; w dokumentacji klienta podać obie) |
| YuNet, zbiór treningowy WIDER FACE | `CC-BY-NC-ND-4.0` (wg decyzji właściciela projektu) | --- | --- | **niepotwierdzone** przeze mnie (README repo treningowego potwierdza tylko użycie WIDER Face do treningu, nie licencję) |
| RF-DETR (kod i wagi Nano–Large), YOLO-MIT | Apache-2.0 / MIT | --- | --- | **niepotwierdzone** (z pamięci, nie otwierano repozytoriów) |
| Poprzedni wpis (A2.1 i A2.2 wcześniej) o Open Images „CC-BY-2.0 głównie" | --- | --- | --- | **zastąpiony** wierszami powyżej |

Z powyższego: licencja kodu YOLOX jest czysta (Apache-2.0), natomiast **status licencyjny gotowych wag COCO jest niepotwierdzony**.
Wagi, które dostarczymy klientowi, będą naszym dotrenowaniem; startowe wagi COCO to element ryzyka (patrz STATUS.md).
Obrazy Open Images wymagają atrybucji CC BY (plik `ATTRIBUTION` z autorami i adresami generowany przez skrypt przygotowania danych).

### Zależność: opencv-python-headless
- Potrzebna do skalowania klatek i (później) dekodowania. Licencja OpenCV 4.5+: Apache-2.0; paczka wheel zawiera
  build FFmpeg na LGPL. **Niepotwierdzone** (nie czytano LICENSE z paczki). Dodana jako extra `vision` w `pyproject.toml`.

## 2026-12-11 · A2.3 Maskowanie obrazu i wpięcie `process_video`

- **Tryby maski:** domyślnie `pixelate` (≤ 6 bloków wzdłuż krótszego boku obszaru), alternatywnie `blur`
  (Gauss, sigma = 0,5 × krótszy bok). Pikselizacja usuwa informację, a nie tylko ją zaciera; gaussian jest
  teoretycznie odwracalny przy małej sigmie, więc konfiguracja odrzuca `mask_pixel_blocks` > 12 i
  `mask_blur_sigma_ratio` < 0,25. Obszar powiększany o `mask_padding` (0,15) z każdej strony.
- **Zakres `face`:** w `process_video` obejmuje twarze **i tablice** (jedno z trzech pól zakresu w kontrakcie:
  face/txt/audio). Do potwierdzenia z zespołem; `txt` jeszcze nie ma implementacji (OCR w tyg. 3).
- **Odcinki zamiast detekcji z każdej klatki:** `SegmentBuilder` scala wykrycia (IoU ≥ `segment_iou`, wzrost ramki ≤ 2×)
  w jedną `Detection` z sumą ramek; `hold_ms` (300) przedłuża maskę po chwilowej utracie detekcji.
  To prowizorka do czasu śledzenia z tyg. 5; skutek: maska bywa większa od obiektu, nie mniejsza.
- **Kodowanie:** klatki idą potokiem (`rawvideo`) do ffmpeg: `libx264` (dev) albo `h264_nvenc` (gpu, z fallbackiem
  na libx264, jeśli koder niedostępny). Dźwięk dokłada pipeline (`mux`). Wejście H.265 jest przekodowane do H.264.
- **Wpięcie:** `vision.register()` podmienia atrapę w rejestrze `core`; `core` nie importuje `vision`.
  Kto woła `register()` przy starcie aplikacji (API), jeszcze nie ustalono.


## 2026-12-12 · Zależności bazowe i API (kontrakt v0.3)

Licencje odczytane z metadanych pakietów zainstalowanych w czystym venv (Python 3.13); „potwierdzone” = pole `License-Expression`/`License`/Classifier w metadanych.
Metadane pakietu nie mówią nic o licencjach zależności tranzytywnych ani modeli.

| Pakiet (wersja) | Rola | Licencja z metadanych | Status |
|---|---|---|---|
| `cryptography` 51.0.1 | AES-256-GCM, scrypt/HKDF w `security` | Apache-2.0 OR BSD-3-Clause | potwierdzone |
| `pyotp` 2.12.5 | kody TOTP (2FA) | MIT | potwierdzone |
| `fastapi` 0.168.0 | API | MIT | potwierdzone |
| `pydantic` 2.14.4 | schematy API | MIT | potwierdzone |
| `uvicorn` 0.56.0 | serwer ASGI | BSD-3-Clause | potwierdzone |
| `python-multipart` 0.0.34 | upload plików (formularz multipart) | Apache-2.0 | potwierdzone |
| `httpx` 0.29.0 (extra `dev`) | `TestClient` FastAPI w testach | BSD-3-Clause | potwierdzone |

Wybór: `cryptography` (a nie `pycryptodome`) bo to standardowa biblioteka z AES-GCM i scrypt, aktywnie utrzymywana; `pyotp` to minimalna implementacja RFC 6238.
FastAPI + Pydantic + Uvicorn to stos z CONTRACTS.md (sekcja 6); `python-multipart` jest wymagany przez FastAPI do `Form`/`UploadFile`.

Upload (2026-12-12): `POST /jobs` nie używa `request.form()` (Starlette buforowałby cały plik przed sprawdzeniem limitu), tylko strumieniowego `python_multipart.MultipartParser` z tej samej, już zatwierdzonej biblioteki, więc limit `max_upload_bytes` działa w trakcie zapisu. Reszta to biblioteka standardowa (`secrets`, `csv`, `asyncio.to_thread`); nowych zależności nie ma.

## 2026-12-12 · faster-whisper + CTranslate2 (ASR)

| Pakiet (wersja) | Licencja z metadanych | Status |
|---|---|---|
| `faster-whisper` 1.2.1 | MIT | potwierdzone |
| `ctranslate2` 4.9.2 | MIT | potwierdzone |
| `av` 19.0.2 (rozważane, **odrzucone**) | BSD-3-Clause (binding); koło Windows zawiera `libx264`/`libx265` (GPL) | odrzucone 2026-12-12, usunięte z extra `audio` |
| `onnxruntime` 1.32.0 (extra `cpu`) | MIT | potwierdzone |

- Wagi modeli Whisper (konwersje CTranslate2 pobierane z Hugging Face) mają własną licencję, nieobjętą metadanymi pakietu: **niepotwierdzone** (do sprawdzenia przy pobraniu, zob. `scripts/download_models.py`).
- `faster-whisper` 1.2.1 wymaga CPU `onnxruntime` (potwierdzone: pip doinstalował go w czystym venv). Extras `cpu` i `gpu` wykluczają się; procedura dla GPU w `README.md` (niesprawdzone na GPU).
- `av` (PyAV) zostało odrzucone tego samego dnia: patrz sekcja poniżej. Dekodowanie MP3 idzie przez FFmpeg.

## 2026-12-12 · Odrzucenie PyAV (odczyt i zapis audio)

Produkt jest komercyjny. Binding PyAV jest na BSD-3-Clause, ale koło Windows (delvewheel, PyAV 19.0.2)
dostarcza `libx264` i `libx265`, które są na GPL. Tego nie da się oddzielić od instalacji `av` z pip,
więc pakiet nie wchodzi do zależności.

Zamiast tego:
- WAV (1–2 kanały, PCM 8/16/24/32-bit) czytamy i zapisujemy biblioteką standardową `wave` oraz numpy.
  Zapis jest zawsze PCM 16-bit. Więcej niż dwa kanały odrzucamy (`unsupported_channels`).
- MP3 dekodujemy i kodujemy przez FFmpeg uruchamiany jako proces (`core.media.split_streams` i `mux`),
  z przejściem przez tymczasowy WAV. Licencja FFmpeg (LGPL albo GPL) zależy od builda i zostaje poza pip,
  tak jak w decyzji z 2026-12-01.
- Bitrate MP3 po wyciszeniu nie jest zachowany: `mux` woła `libmp3lame` bez `-b:a`.

`faster-whisper` i CTranslate2 zostają (MIT). VAD Silero w faster-whisper korzysta z `onnxruntime` (extra `cpu`).

**Zostaje:** `faster-whisper` 1.2.1 deklaruje `av>=11`. Czysty `pip install -e ".[dev,vision,audio,cpu]"`
i tak instaluje PyAV 19.0.2 (koło Windows z `libx264`/`libx265`, GPL), choć kod `src/audio` go nie importuje.
`pip check` jest wtedy czysty, bo zależność jest spełniona. To nie zamyka problemu licencji.

## 2026-12-12 · YuNet: wariant dynamiczny i kafelkowanie (zostaje plik 2023mar)

Sprawdzone w `opencv/opencv_zoo`, katalog `models/face_detection_yunet` (README i lista plików z API GitHub, 2026-12-12):

| Plik | Wejście ONNX | Licencja | SHA-256 | Decyzja |
|---|---|---|---|---|
| `face_detection_yunet_2023mar.onnx` | stałe 640×640 (już w użyciu) | MIT (plik `LICENSE` w tym katalogu, „Copyright (c) 2020 Shiqi Yu") | `8F2383E4DD3CFBB4553EA8718107FC0423210DC964F9F4280604804ED2552FA4` (wcześniej) | zostaje |
| `face_detection_yunet_2023mar_int8.onnx` | stałe (kwantyzacja) | MIT, ten sam katalog | nie pobierano | odrzucone: nie rozwiązuje stałego wejścia |
| `face_detection_yunet_2023mar_int8bq.onnx` | stałe (kwantyzacja blokowa) | MIT, ten sam katalog | nie pobierano | odrzucone: j.w. |
| `face_detection_yunet_2026may.onnx` | dynamiczne: `[1, 3, height, width]` (symboliczne `height` i `width`); głowy `cls`/`obj`/`bbox`/`kps` na stride 8/16/32 | MIT, ten sam plik `LICENSE` | `EBAFCE4E3C118D6554634BE5C27AB333B4C047A9A8C3FAF1D7CF93101C22F0F0`, 229 738 B, pobrane do katalogu tymczasowego, **nie** dodane do repo | ocenione, niepodmieniane |

README Zoo mówi, że `2026may` to reeksport `2023mar` ze statycznych wymiarów H/W na symboliczne, pod silnik ONNX Runtime w OpenCV 5. Potwierdzone sesją ONNX Runtime (CPU): wejście ma wymiary symboliczne. Zakres twarzy z treningu zostaje około 10–300 px **na tensorze**, nie na klatce 4K.

Nie podmieniam zatwierdzonego pliku `2023mar`, bo:
- to te same wagi, tylko inny kształt grafu;
- jeden przebieg na pełnym 4K jest cięższy niż kafelki 640 px i wymagałby przerobienia dekodera zakotwiczonego na 640;
- skuteczności i tak nie da się zmierzyć bez prawdziwych twarzy.

Zamiast tego klatki o dłuższym boku ≥ 1920 px (powyżej 1080p) dostają kafelkowanie, tak jak tablice (`face_tiling: auto` w `config/profiles.yaml`). To czas, nie recall.

## 2026-12-12 · Koder wideo: H.265 zostaje H.265, NVENC tylko po próbie

Zapis z A2.3 („wejście H.265 jest przekodowane do H.264") przestaje obowiązywać.
H.265 na wejściu idzie w `libx265` (profil z `h264_nvenc` w ustawieniach bierze `hevc_nvenc`), ze znacznikiem `hvc1` także przy składaniu w `core.media.mux`.
`h264_nvenc` / `hevc_nvenc` są używane tylko wtedy, gdy `ffmpeg -encoders` je wymienia **i** kodowanie jednej klatki kończy się kodem 0. Inaczej zostaje `libx264`.
Próba jednej klatki nie jest pomiarem na RTX: w logu `nvenc=unverified_on_gpu`. **Niesprawdzone na GPU.**

## 2026-12-12 · Modele pobierane przez `scripts/download_models.py` (przypięte wersje i SHA-256)

Tabela jest czytana przez skrypt (wiersze zaczynające się od `| `klucz` | `sha256``): to jedyne źródło skrótów.
Skróty `model.bin` zgodne z SHA-256 LFS na Hugging Face; pozostałe policzone po pobraniu przypiętej rewizji.

- YuNet: `opencv/opencv_zoo` commit `48b10fa505aeb51fbd127fc60a5c660040e823b7`, katalog `models/face_detection_yunet`, licencja MIT.
- Whisper (CTranslate2): `Systran/faster-whisper-base` rewizja `ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66`; `Systran/faster-whisper-small` rewizja `536b0662742c02347bc0e980a01041f333bce120`. Karta modelu na HF: licencja `mit` (**wagi i dane treningowe Whispera: niepotwierdzone poza kartą modelu**).
- Profil `dev`: YuNet + Whisper base. Profil `gpu`: YuNet + Whisper small. Wagi YOLOX nie są pobierane (jeszcze ich nie ma).

| Klucz | SHA-256 | Rozmiar |
|---|---|---|
| `yunet/face_detection_yunet_2023mar.onnx` | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` | 232 589 B |
| `faster-whisper-base/config.json` | `56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a` | 2 309 B |
| `faster-whisper-base/model.bin` | `d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9` | 145 217 532 B |
| `faster-whisper-base/tokenizer.json` | `fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab` | 2 203 239 B |
| `faster-whisper-base/vocabulary.txt` | `34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913` | 459 861 B |
| `faster-whisper-small/config.json` | `b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828` | 2 370 B |
| `faster-whisper-small/model.bin` | `3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671` | 483 546 902 B |
| `faster-whisper-small/tokenizer.json` | `fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab` | 2 203 239 B |
| `faster-whisper-small/vocabulary.txt` | `34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913` | 459 861 B |

## 2026-12-14 · A3.0 Wybór silnika dla FR-05 (tekst w kadrze): ZATWIERDZONE (wdrożone w A3.1, patrz niżej)

**Stan wiedzy:** nic nie pobrano ani nie zainstalowano, niczego nie zmierzono i nie otwierano stron repozytoriów.
Licencje, rozmiary i czasy poniżej pochodzą z wiedzy ogólnej: **niepotwierdzone** (potwierdzić przy pobraniu, jak w A2.2).
Czasy to **szacunki rzędu wielkości**, nie nasze pomiary; mierzymy w A3.1 (wyniki do `docs/pomiary/`).
Założenia: klatka 720p, 1 wątek–kilka wątków CPU laptopa, RTX 3060 Ti przez ORT CUDA.

### Wniosek wstępny: wystarczy sam detektor tekstu
Maskujemy każdy blok i nie czytamy treści, więc **moduł rozpoznawania liter (rec) i klasyfikator kąta są zbędne**.
Konsekwencje: (1) polskie znaki nie wpływają na wynik, bo detektor DBNet/CRAFT jest niezależny od alfabetu i języka
(ryzyko: wzorce rzadkie w danych treningowych, np. mały, stylizowany tekst; do zmierzenia); (2) odpada ok. 2/3 czasu pełnego OCR
i modele rozpoznawania; (3) w logach nie ma treści z kadru z założenia (zgodne z regułą „bez danych osobowych w logach").
Maska to prostokąt, więc z wielokątów detektora wystarczy `cv2.boundingRect`/`minAreaRect` z marginesem (`mask_padding`).

### Tabela kandydatów
| Kandydat | Licencja kodu / wag | Przez onnxruntime? | Polskie znaki | Rozmiar modeli | Czas/klatkę 720p CPU / RTX (szac.) | Uruchomienie w `dev` |
|---|---|---|---|---|---|---|
| **PP-OCR (DBNet) tylko detektor, własny wrapper na ORT** (np. `PP-OCRv3/v4/v5 det mobile`) | Apache-2.0 (PaddleOCR) / wagi Apache-2.0 w repozytorium; dane treningowe PP-OCR częściowo własne Baidu: niepotwierdzone. Ta sama rodzina jest w `opencv_zoo` (PP-OCRv3 det, zoo Apache-2.0) | **tak**, jest to zwykły ONNX; zero Paddle | detekcja niezależna od alfabetu; rozpoznawanie niepotrzebne | mobile ok. 2–5 MB; server ok. 80–115 MB | mobile: 80–250 ms / 5–15 ms; server: 0,6–1,5 s / 20–40 ms | `onnxruntime` (extra `cpu`) + `opencv-python-headless` (już są); jedyny nowy kod to pre/postprocessing DB (ok. 100 linii, bez `pyclipper`/`shapely`); plik ONNX przez `download_models.py` z SHA-256 |
| **RapidOCR** (`rapidocr` / `rapidocr-onnxruntime`) | Apache-2.0 (kod); modele z PP-OCR, Apache-2.0 | **tak** (onnxruntime), także OpenVINO/inne | tak, ale po polsku trzeba modelu rozpoznawania `latin` (PP-OCRv3 latin, alfabet łaciński z ogonkami; **do potwierdzenia słownik**); domyślny `ch/en` ogonków nie zna | det mobile ok. 2–5 MB, rec ok. 8–10 MB, cls ok. 1 MB | pełny (det+cls+rec): 0,3–1 s / 40–150 ms; z `use_rec=False`: jak wiersz wyżej + narzut | `pip install rapidocr` w venv projektu; **uwaga:** pakiet deklaruje `opencv-python` (nie `headless`), co koliduje z naszym `opencv-python-headless`: do sprawdzenia w czystym venv przed użyciem |
| **PaddleOCR** (pakiet natywny) | Apache-2.0 | nie natywnie (wymaga `paddlepaddle`, ciężki framework); ONNX tylko po `paddle2onnx` | tak (modele `latin`) | framework ok. 200 MB+ do kilkuset MB; modele jak wyżej | CPU: 0,3–1 s (jak RapidOCR) / GPU: 30–100 ms (Paddle GPU, osobny CUDA) | odrzucone: te same wagi dostajemy przez ONNX bez frameworka; zgodność z Pythonem 3.13: niesprawdzona |
| **docTR** (Mindee) | Apache-2.0 (kod); wagi Apache-2.0 wg README (**niepotwierdzone**) | nie natywnie (PyTorch/TF); ONNX przez osobny projekt **OnnxTR** (Apache-2.0) | detekcja: tak; rozpoznawanie: słownik `french`/`multilingual`, ogonki PL (ł, ś, ż) nieobecne w domyślnych wagach | `db_mobilenet_v3_large` ok. 15–20 MB; `db_resnet50` ok. 100 MB; rec ok. 60–100 MB | mobilenet: 150–400 ms / 20–50 ms; resnet50: 1–2 s / 30–80 ms | `pip install python-doctr[torch]` ciągnie torch (~200 MB CPU); lżej: OnnxTR (ORT) |
| **EasyOCR** | Apache-2.0 (kod); wagi `craft_mlt_25k.pth` i rec: licencja wag niepotwierdzona | nie (PyTorch); eksport CRAFT do ONNX istnieje w społeczności, niewspierany | tak (`pl`, `en`, model łaciński) | CRAFT ok. 80 MB, rec ok. 15–50 MB + torch ok. 200 MB (CPU) / ok. 2,5 GB (CUDA) | CPU: 1–4 s (domyślny canvas 2560) / GPU: 40–120 ms | `pip install easyocr` (torch, torchvision, scikit-image, scipy); `readtext` z `detect()` bez rec: `reader.detect(img)`; model pobiera sam (trzeba wyłączyć i przypiąć) |
| **Tesseract** | Apache-2.0 (silnik); `tessdata` Apache-2.0 | nie (C++, osobny binarny) | tak, `pol.traineddata` | silnik ok. 40 MB (Windows) + dane ok. 15–30 MB/jęz. | CPU: 0,3–2 s / brak GPU | wymaga instalacji systemowej (poza zasadą „nic globalnie") i `pytesseract`; projektowany pod dokumenty, słaby na tekście w scenie; `image_to_data` jako detektor ma niski recall na wideo |
| EAST (OpenCV `cv2.dnn`) | Apache-2.0 (OpenCV); wagi `frozen_east_text_detection.pb` do sprawdzenia | przez `cv2.dnn`, nie ORT | niezależny od alfabetu | ok. 95 MB | ok. 150–400 ms / brak GPU w naszym buildzie | odrzucony: wyraźnie niższy recall niż DB/CRAFT na małym tekście |

Pominięte z oceny: Surya (GPL kod, wagi CC-BY-NC-SA, PyTorch, ciężki), MMOCR (ciężki łańcuch mmcv).

### Rekomendacja (zatwierdzona przez użytkownika 2026-12-14)
- **Wybór główny: detektor PP-OCR/DBNet (rodzina PaddleOCR) w ONNX, tylko detekcja, własny cienki wrapper na `onnxruntime`.**
  Powody: (1) jedyny kandydat zgodny ze stosem bez nowych frameworków (ORT i OpenCV headless już są, ten sam wzorzec co YuNet i YOLOX);
  (2) model mobile jest mały i szybki na CPU, więc „co N klatek" wystarczy dla dev; (3) lepszy recall niż EAST i Tesseract na tekście w scenie;
  (4) wersja `server` (ok. 100 MB) w profilu `gpu` bez zmiany kodu; (5) licencja Apache-2.0, ta sama co YOLOX.
  Profil `dev`: wariant mobile, długi bok ok. 960 px, tekst na 4K wymaga kafelkowania (jak tablice).
  Wersja modelu (v3/v4/v5) i źródło pliku (`opencv_zoo` `text_detection_ppocr` vs. RapidOCR/HF) do ustalenia w A3.1 po sprawdzeniu licencji i SHA-256;
  `opencv_zoo` jest preferowane, bo już przypinamy z niego YuNet.
- **Rezerwa: EasyOCR (tylko detektor CRAFT)**, jako opcjonalny extra, gdy po strojeniu progów (`det_db_thresh`, `box_thresh`, `unclip_ratio`),
  wariancie `server` i kafelkowaniu recall na naszym zbiorze nadal < 95%. Powód: inna architektura (CRAFT, pole znakowe), zwykle lepszy na małym,
  rozciągniętym i krzywym tekście, więc błędy się nie powielają; można też **scalać** prostokąty obu detektorów (suma, więcej masek, nie mniej).
  Koszt: PyTorch (ciężki), wolniejszy na CPU; `scripts/download_models.py` musi przypiąć wagi.
- Pełny RapidOCR zostaje opcją tylko wtedy, gdy kiedyś trzeba czytać treść (np. filtr „maskuj tylko tekst z danymi"); dziś nie jest potrzebny.

### Ryzyka i czego nie wiemy
- Recall 95% (FR-05) jest **niezmierzony**; PP-OCR trenowano głównie na tekście chińskim i angielskim, łaciński tekst z ogonkami powinien być wykrywany, ale to założenie.
- Detektor wykrywa bloki tekstu na klatce; napisy przesuwające się, rozmycie ruchu i bardzo mały tekst na 4K to osobne przypadki testowe w A3.1.
- Nowe zależności w rekomendacji: żadne w pip (jeśli wrapper własny); `pyclipper`/`shapely` pominięte celowo. Plik wag dojdzie do tabeli SHA-256 w A3.1.

### 2026-12-14 · A3.1 Zatwierdzone: detektor tekstu PP-OCRv3 (DBNet) z `opencv_zoo`

Zgoda użytkownika na rekomendację A3.0. Źródło wag sprawdzone 2026-12-14 (API GitHub i pobranie plików):

| Pozycja | Wartość | Stan |
|---|---|---|
| Repozytorium i commit | `opencv/opencv_zoo` commit `48b10fa505aeb51fbd127fc60a5c660040e823b7` (ten sam pin co YuNet), katalog `models/text_detection_ppocr` | potwierdzone |
| Licencja katalogu | `Apache License 2.0` (plik `LICENSE`, 11 437 B, SHA-256 `609AAAC97719DA6B71CD3FFD08B5DE08B75F582E5C50A196FAB522B6D5087714`; README: „All files in this directory are licensed under Apache 2.0") | potwierdzone |
| Pochodzenie wag | PP-OCRv3 det (PaddleOCR, Baidu), konwersja do ONNX w Zoo; README linkuje oryginały `en_PP-OCRv3_det_infer` i `ch_PP-OCRv3_det_infer`. Dane treningowe PP-OCR nie są w całości opisane | licencja wag Apache-2.0 przez katalog Zoo; **dane treningowe niepotwierdzone** |
| Plik | `text_detection_en_ppocrv3_2023may.onnx`, 2 423 490 B. Plik `text_detection_cn_ppocrv3_2023may.onnx` ma **identyczny** skrót (to ten sam plik) | potwierdzone (porównane SHA-256) |
| Pobieranie | pliki `.onnx` w Zoo są w Git LFS: `raw.githubusercontent.com` zwraca wskaźnik (132 B); treść daje `media.githubusercontent.com/media/opencv/opencv_zoo/<commit>/...` | potwierdzone |
| Wejście modelu | dynamiczne wymiary H/W (demo Zoo używa 736x736); normalizacja ImageNet (mean 123,675/116,28/103,53, std 0,229/0,224/0,225), RGB | z `ppocr_det.py` w Zoo; do sprawdzenia sesją ORT w testach |

[ODSTĘPSTWO] od A3.0: w Zoo **nie ma** wariantu `server`, więc profil `gpu` używa tego samego pliku (mobile) z większym bokiem wejścia i
gęstszym próbkowaniem. Cięższy model `server` (wymaga innego źródła i konwersji) zostaje opcją, jeśli recall nie osiągnie celu.
Warianty `int8` i `int8bq` z Zoo odrzucone (README: niestabilne wyniki).

Parametry detektora (progi, rozmiar wejścia, odstępy próbkowania) są w `config/profiles.yaml` (sekcja `vision`, pola `text_*`, `scene_change_*`).

Wdrożone (A3.1): `DbTextDetector` (sesja ORT, wejście skalowane do `text_det_side` i zaokrąglone do 32, mapa DB -> kontury ->
`text_box_thresh` -> rozszerzenie `area*ratio/perimeter` bez `pyclipper`/`shapely`, ramka `boundingRect`). Wartości domyślne:
`text_thresh 0,3`, `text_box_thresh 0,5`, `text_unclip_ratio 1,6`, `text_min_box_px 6`, `text_det_side` 960 (`dev`) / 1280 (`gpu`),
tekst co 10 (`dev`) / 5 (`gpu`) klatek oraz przy cięciu sceny (`scene_change_threshold 0,12`, miniatura 64x36 w szarości,
odstęp >= 200/100 ms). Kafelki 1280 px od dłuższego boku 2400 (`dev`, czyli powyżej 1080p) i 1920 (`gpu`).
Progi są wartościami startowymi z literatury (PaddleOCR) i nie były strojone na zbiorze testowym.
Pierwszy pomiar (syntetyk, laptop CPU): `docs/pomiary/2026-12-14_laptop-cpu_tekst_syntetyczny.json`.
Zmiana względem planu: przy dłuższym boku 1920 (1080p) kafelki z progiem 1920 dawały ok. 2,6 s na klatkę CPU
(ok. 341 ms bez kafelków), więc w `dev` próg to 2400. Mały tekst na 1080p w `dev` jest wykrywany po zmniejszeniu do 960 px
(syntetyczny 18 px: pokryty), ale rzeczywisty mały tekst wymaga pomiaru na zbiorze testowym.

| Klucz | SHA-256 | Rozmiar |
|---|---|---|
| `textdet/text_detection_en_ppocrv3_2023may.onnx` | `03f550c6b406fda8bf54bd8327815f6c7e2edd98cea02348c93d879254366587` | 2 423 490 B |

### Jak to zmierzyć w A3.1 (po zgodzie)
Klipy `ffmpeg drawtext` (PL/EN, ogonki, rozmiary 12–120 px), TextOCR (walidacja, CC BY 4.0) i własne klipy; recall i precision IoU ≥ 0,5,
czas na klatkę 720p/1080p/4K z kafelkami (log `perf`), wyniki do `docs/pomiary/`.
## 2026-12-14 · A3.3 Pseudonimizacja odwracalna: wycinki oryginału i `restore_original` (FR-10)
**Decyzja (zatwierdzona przez użytkownika 2026-12-14):** zapisujemy tylko fragmenty spod masek i wyciszeń, nie cały plik.
- **Szyfrowanie:** jedna warstwa, `security.save_mapping` (AES-256-GCM, podklucz HKDF z hasła głównego, AAD = `job_id` + `det_id`). Dodatkowe `encrypt_blob` w `core` odrzucone: podwójne szyfrowanie bez zysku, a `core` musiałby znać hasło.
- **Format wycinków obrazu:** MKV z H.264 (`libx264`, crf 12, `yuv444p`, GPL, dopuszczone w projekcie akademickim) przez ffmpeg jako domyślny; `ffv1` (LGPL, bezstratny) w konfiguracji `restore_patch_codec`. Blob: `ANP1` + JSON z obszarem i numerem pierwszej klatki + MKV, więc jest samodzielny.
- **Rozmiar i pamięć:** kawałki po 10 s (`restore_part_seconds`), limit blobu 256 MB (SQLite ma limit 1 GB, a szyfrowanie trzyma bufor kilkukrotnie). W pamięci jest jeden kawałek naraz (generator `iter_original_patches`, zapis od razu).
- **Pomiar (klip demo 27,8 s, 720p, `dev`, `docs/pomiary/2026-12-14_laptop-cpu_odzyskiwanie_demo.json`):** 102 kawałki obrazu, 8,04 MB obrazu i 0,56 MB audio po szyfrowaniu, największy blob 0,89 MB; zapis oryginałów 22,5 s, odzyskanie 21,7 s; PSNR w obszarach masek po odzyskaniu 33,5–38,3 dB (mediana 37,1). Ekstrapolacja liniowa na 30 min 720p: ok. 0,5 GB; 4K ok. 9x więcej pikseli, więc rzędu 4–5 GB. To oszacowanie, nie pomiar 4K.
- **PSNR:** po odzyskaniu obraz przechodzi drugie kodowanie stratne (wynik anonimizacji crf 18 `yuv420p`), więc PSNR nie jest bezstratny; w teście syntetycznym 46,9 dB (twarz) i 38,0 dB (tekst). Próg testu: 35 dB.
- **Dysk:** odszyfrowane wycinki leżą w katalogu tymczasowym `data_dir/restore-*` tylko w czasie odzyskiwania i znikają z nim (try/finally). Wynik odzyskania (`*_restored.*`) jest jawnym plikiem, jak oryginał.
- **Nowe pliki:** `src/vision/originals.py`, `src/core/restore.py`. Zależności: bez nowych (ffmpeg, OpenCV, numpy, `security`). Licencje bez zmian.
- **Ograniczenia:** brak retencji tych wpisów (5–30 dni; zadanie C/B w kolejnych tygodniach); render po edycji detekcji (C) musi wywołać `save_originals` ponownie; przy detekcjach nakładających się obraz jest przywracany z oryginału obu (poprawnie), ale zmiana `bbox` po zapisie wymaga ponownego zapisu.

## 2026-12-14 · A3.4 Tablice rejestracyjne: gotowe wagi YOLOv9 z `open-image-models` (FR-04)

**Decyzja:** zamiast trenować YOLOX używamy gotowego detektora ONNX z pakietu `open-image-models` 0.6.0 (extra `plates` w `pyproject.toml`, wersja przypięta). YOLOX-s zostaje rezerwą (`scripts/prepare_plates_dataset.py`, `scripts/train_plates.py` bez zmian, nieużywane).

| Co | Licencja | Źródło informacji |
|---|---|---|
| Pakiet `open-image-models` 0.6.0 | MIT | metadane pakietu (`License-Expression: MIT`), sprawdzone w czystym venv |
| Wagi `yolo-v9-*-license-plates-end2end.onnx` | **niepotwierdzona**; pochodne YOLOv9 (WongKinYiu/yolov9, GPL-3.0) | autorzy nie podają licencji wag; GPL dozwolone w projekcie akademickim |
| Dane treningowe wag | **niepotwierdzone** | autorzy nie dokumentują zbioru |

- **Zależności:** pakiet wymaga tylko `numpy`, `opencv-python-headless`, `rich`, `tqdm`; `onnxruntime` NIE jest jego twardą zależnością (jest w extra `onnx`/`onnx-gpu`, pominiętych), więc o CPU/GPU decydują nasze extra `cpu`/`gpu` (nie oba naraz). W czystym venv z `onnxruntime 1.32.0`: `pip check` bez błędów.
- **Pobieranie:** `scripts/download_models.py` bierze wagi z wydania `assets` pakietu (URL w skrypcie), ze sprawdzeniem SHA-256 z tabeli poniżej. Pakiet używamy z lokalną ścieżką (`create_detector(ścieżka, backend="yolo_v9", class_labels=("License Plate",))`), więc pakiet sam niczego nie pobiera.
- **Profile:** `dev` = `yolo-v9-t-640` (mały, CPU), `gpu` = `yolo-v9-s-608` (wyższy recall). Próg `plate_score_threshold: 0.15` (niższy niż domyślne 0.25 pakietu: przy maskowaniu ważniejszy jest recall niż precyzja).
- **Metryki autorów** (P/R/mAP z README pakietu) NIE są naszym wynikiem. FR-04 pozostaje „w toku, niezmierzony", dopóki nie zmierzymy na własnym zbiorze (PP4AV na maszynie RTX).

| Klucz | SHA-256 | Rozmiar |
|---|---|---|
| `plates/yolo-v9-t-640-license-plates-end2end.onnx` | `c3c1026ca7d0585dd88084d68182dd897113712fa734ae1557ca70174440c076` | 7 835 770 B |
| `plates/yolo-v9-s-608-license-plates-end2end.onnx` | `2b878b38d9aa07b6ddc3ea75c4ffcb39869bc5c218e0a14002f60ab2f7b0be9a` | 28 612 350 B |
## 2026-12-14 · A3.5 Publiczne zbiory do pomiarów: licencje

Zbiory służą wyłącznie do lokalnego pomiaru skuteczności detekcji; nie są redystrybuowane i nie trafiają do repo.

| Zbiór | Licencja (wg kart zbiorów, podał właściciel projektu) | Potwierdzenie w pobranych plikach | Uwagi |
|---|---|---|---|
| PP4AV (Hugging Face) | CC BY-NC-ND 4.0 | **niepotwierdzone** (brak README i pliku licencji w `images.zip`, `annotations.zip`) | część obrazów wygląda na klatki z Cityscapes (nazwy plików); warunki Cityscapes **niepotwierdzone** |
| WIDER FACE (część val) | CC BY-NC-ND 4.0 | **niepotwierdzone** (`readme.txt` opisuje tylko format) | spójne z wpisem o YuNet wyżej |
| TextOCR (część val) | CC BY 4.0 | **niepotwierdzone** (pole `info` w JSON puste) | atrybucja przy publikacji wyników; warunki obrazów niepotwierdzone |

ND wyklucza publikowanie zmodyfikowanych wersji zbioru, więc zbiory, skonwertowane adnotacje (`data/samples/public/converted/`)
i wyniki pośrednie zostają poza repozytorium. W repo są tylko skrypty i zbiorcze liczby pomiarów (`docs/pomiary/`).
Przy publikacji lub dystrybucji ocenić od nowa.
