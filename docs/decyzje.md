# Decyzje techniczne

## Kontekst licencyjny

Projekt jest akademicki (praca zaliczeniowa): nie jest komercyjny i nie jest dystrybuowany poza zespół i prowadzącego.
Dlatego licencje GPL, AGPL i niekomercyjne (np. CC-BY-NC) są dopuszczalne, o ile **każda zależność, model i zbiór danych**
ma wpis (nazwa, wersja, licencja, źródło) w tym pliku albo w `THIRD_PARTY_LICENSES.md`.
Zakaz pozostaje dla kodu bez licencji i dla kopiowania cudzego kodu bez atrybucji.
Przy publikacji repozytorium lub dystrybucji produktu licencje trzeba ocenić od nowa.
Wcześniejsze wpisy poniżej, które odrzucają coś „przez licencję komercyjną" (SCRFD, YOLO/Ultralytics, PyAV), są zapisem historycznym.
Zob. też sekcje: „PyAV (`av`): zaakceptowane" i „Wagi YuNet i COCO".

## 2026-12-19 · A4.1a: zadania z API w procesie roboczym (bez nowych zależności)

- **Proces roboczy zamiast wątku:** `python -m src.core.worker <job_dir>` jako podproces `subprocess.Popen`
  (biblioteka standardowa). Powód: modele ML (Whisper, YuNet, tablice) ładują się tylko tam, więc API
  zostaje responsywne, a 8 GB VRAM nie jest dzielone z procesem serwera. Kolejka to jeden wątek w serwerze
  (jedno zadanie naraz), stan zadań jest w plikach JSON, więc przeżywa restart. Odrzucone: Celery/RQ
  (broker = nowa zależność i usługa), `multiprocessing` (fork/spawn ładowałby importy API do workera).
- **Hasło główne:** `getpass` (biblioteka standardowa) w `scripts/run_server.py`; do workera tylko w zmiennej
  środowiskowej podprocesu (argumenty linii poleceń są widoczne dla innych procesów). Worker usuwa zmienną ze
  swojego środowiska po `security.configure()`, żeby nie dziedziczył jej FFmpeg. Ryzyko resztkowe: proces tego
  samego konta systemowego może odczytać środowisko procesu; akceptowalne w modelu lokalnym.
- **Zapis atomowy:** plik tymczasowy w tym samym katalogu, `fsync`, `os.replace`, z ponowieniem przy
  `PermissionError` (Windows odmawia zamiany pliku, który ktoś właśnie czyta).
- **Katalogi:** `ANON_DATA_DIR` (dane zadań) jest rozdzielony od `ANON_SECURITY_DIR`; serwer nie startuje, gdy
  jeden leży w drugim. `data_dir` z profilu to tylko pliki tymczasowe pipeline.
- Licencje: nic nowego (biblioteka standardowa Pythona, PSF).

## 2026-12-19 · Zamknięcie tygodnia 3: wpisy uzupełnione

Każdy wiersz: nazwa, wersja, licencja, źródło, potwierdzenie. Szczegóły i SHA-256 zostają w sekcjach A3.x poniżej.

| Nazwa | Wersja | Licencja | Źródło | Potwierdzenie |
|---|---|---|---|---|
| Pakiet `open-image-models` | 0.6.0 (extra `plates`) | MIT | metadane pakietu (`License-Expression: MIT`); github.com/ankandrew/open-image-models | **potwierdzone** (metadane, czysty venv, A3.4) |
| Wagi tablic YOLOv9 `yolo-v9-t-640` (`dev`) i `yolo-v9-s-608` (`gpu`), pliki `*-license-plates-end2end.onnx` | wydanie `assets` pakietu; SHA-256 w A3.4 | **niepotwierdzona**; pochodne YOLOv9 (GPL-3.0); dane treningowe niepotwierdzone | github.com/ankandrew/open-image-models, wydanie `assets` | licencja wag **niepotwierdzona**; SHA-256 plików **potwierdzone** po pobraniu |
| PP-OCRv3 DB `text_detection_en_ppocrv3_2023may.onnx` | opencv_zoo commit `48b10fa`; SHA-256 w A3.1 | Apache-2.0 (katalog Zoo) | github.com/opencv/opencv_zoo, `models/text_detection_ppocr` | licencja katalogu **potwierdzona**; dane treningowe PP-OCR **niepotwierdzone** |
| Kafelkowanie `face_tiles` / `plate_tiles` | parametry: 640×640, zakładka 0,25, `global_pass`, NMS IoU 0,5, limit 48, `full_every_n_frames` 5 | brak nowej zależności (kod własny) | `config/profiles.yaml`, `src/vision/tiling.py` | parametry **potwierdzone** w konfiguracji; **pomiar na RTX otwarty** (czas, VRAM, wartość N) |
| PP4AV | HF `pp4av`, część nie-fisheye | CC BY-NC-ND 4.0 (karta wg właściciela) | huggingface.co (PP4AV) | **niepotwierdzone** w pobranych plikach; Cityscapes **niepotwierdzony** |
| WIDER FACE val | część walidacyjna | CC BY-NC-ND 4.0 (karta wg właściciela) | shuoyang1213.me/WIDERFACE | **niepotwierdzone** w pobranych plikach |
| TextOCR val | 0.1 | CC BY 4.0 (karta wg właściciela) | strona zbioru TextOCR | **niepotwierdzone** w pobranych plikach; pomiar FR-05 na TextOCR **niezmierzone** |
| FLEURS | google/fleurs, pl_pl i en_us (plan) | CC-BY 4.0 | huggingface.co/datasets/google/fleurs | licencja z karty zbioru, **niepotwierdzona** pobraniem w tym repo; WER small/medium **niezmierzone** (zbiór nie był użyty w pomiarze tygodnia 3) |
| Protokół pomiaru | `eval_detections.py --protocol` od 2026-12-18 | nie dotyczy (procedura) | `docs/zbior_testowy.md`, `docs/analiza_pp4av.md` | zapis **potwierdzony** w dokumentacji; progi 24/32 px **czekają na zatwierdzenie prowadzącego** |
| SCRFD-10G `det_10g.onnx` (paczka `buffalo_l` v0.7) | SHA-256 `5838f7fe…b85b5b91` | kod insightface MIT; wagi **tylko badania niekomercyjne** | github.com/deepinsight/insightface, release v0.7 | licencja z README **potwierdzona**; **propozycja, czeka na zatwierdzenie**; nic nie wdrożono |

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
Próba jednej klatki nie jest pomiarem na RTX. 2026-12-14, RTX 3060 Ti (FFmpeg 9.1 Gyan full build): `h264_nvenc` i `hevc_nvenc` są na liście koderów, a próba jednej klatki kończy się kodem 0 (`vision.video._probe_encode` zwraca `True` dla obu). **Sprawdzone na GPU**; pomiary w `STATUS.md` (Pomiary). Uwaga: stała etykieta `nvenc=unverified_on_gpu` w logu `choose_encoder` (`src/vision/video.py`) jest już nieaktualna; kod pipeline nie był tu zmieniany.

## 2026-12-12 · Modele pobierane przez `scripts/download_models.py` (przypięte wersje i SHA-256)

Tabela jest czytana przez skrypt (wiersze zaczynające się od `| `klucz` | `sha256``): to jedyne źródło skrótów.
Skróty `model.bin` zgodne z SHA-256 LFS na Hugging Face; pozostałe policzone po pobraniu przypiętej rewizji.

- YuNet: `opencv/opencv_zoo` commit `48b10fa505aeb51fbd127fc60a5c660040e823b7`, katalog `models/face_detection_yunet`, licencja MIT.
- Whisper (CTranslate2): `Systran/faster-whisper-base` rewizja `ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66`; `Systran/faster-whisper-small` rewizja `536b0662742c02347bc0e980a01041f333bce120`; do pomiarów WER (E7, 2026-12-21) dodano `Systran/faster-whisper-medium` rewizja `08e178d48790749d25932bbc082711ddcfdfbc4f` (MIT wg karty; 1,5 GB) i `Systran/faster-whisper-large-v3` rewizja `edaa852ec7e145841d8ffdb056a99866b5f0a478` (MIT wg karty; 3,1 GB; skróty małych plików policzone po pobraniu przypiętej rewizji, `model.bin` zgodny z SHA-256 LFS). Karta modelu na HF: licencja `mit` (**wagi i dane treningowe Whispera: niepotwierdzone poza kartą modelu**).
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
| `faster-whisper-medium/config.json` | `3622a2ddc41ec0e0fd4e68c13c6830f03b90c38d89aaad184de02c8c642cf807` | 2 257 B |
| `faster-whisper-medium/model.bin` | `9b45e1009dcc4ab601eff815b61d80e60ce3fd8c74c1a14f4a282258286b51ae` | 1 527 906 378 B |
| `faster-whisper-medium/tokenizer.json` | `fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab` | 2 203 239 B |
| `faster-whisper-medium/vocabulary.txt` | `34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913` | 459 861 B |
| `faster-whisper-large-v3/config.json` | `a9306624f5ec14270a014b647e5c316b6e03a662c369758d1b90697a7b0655b9` | 2 394 B |
| `faster-whisper-large-v3/model.bin` | `69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1` | 3 087 284 237 B |
| `faster-whisper-large-v3/preprocessor_config.json` | `7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711` | 340 B |
| `faster-whisper-large-v3/tokenizer.json` | `6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca` | 2 480 617 B |
| `faster-whisper-large-v3/vocabulary.json` | `c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1` | 1 068 114 B |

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
| FLEURS (pl/en, WER) | CC-BY 4.0 | **niepotwierdzone** w tym repo (karta Hugging Face; zbioru nie pobierano do pomiaru tygodnia 3) | planowany pomiar WER small/medium; tydzień 3: **niezmierzone** |

ND wyklucza publikowanie zmodyfikowanych wersji zbioru, więc zbiory, skonwertowane adnotacje (`data/samples/public/converted/`)
i wyniki pośrednie zostają poza repozytorium. W repo są tylko skrypty i zbiorcze liczby pomiarów (`docs/pomiary/`).
Przy publikacji lub dystrybucji ocenić od nowa.

## Kafelkowanie twarzy i tablic (2026-12-18)

**Decyzja (wdrożenie, parametry):** `face_tiles` / `plate_tiles` w `config/profiles.yaml`: kafelki 640×640, zakładka 25%,
przebieg globalny obok kafelków, scalanie NMS (IoU 0,5) i usuwanie ramek uciętych granicą kafelka (≥ 90% pola w większej
ramce z innego przebiegu), limit 48 kafelków na klatkę (po przekroczeniu: mniejsza zakładka, potem większe kafelki,
ostrzeżenie `tiles_capped`, bez pomijania obszaru). Profil `gpu`: tablice zawsze, twarze od szerokości ≥ 1280 px;
`dev`: wyłączone. Wideo: pełne kafelkowanie co 5 przebiegów, w pośrednich przebieg globalny + propagacja ramek.
**Uzasadnienie:** `docs/analiza_pp4av.md` (kroki 4–5): kafelki 640 podniosły recall tablic z 31,9% do 79,2% i twarzy
12–24 px o kilkanaście punktów; poprzednio kafelki dla tablic nie włączały się nigdy w PP4AV (próg 2400 px), a dla twarzy
od 1920 px. Zastąpiło to kluczy `face_tiling*`, `plate_tiling*` (usunięte). Bez nowych zależności i modeli.
**Koszt:** 6–8 dodatkowych przebiegów sieci na klatkę 720p–1080p, ok. 40 dla 4K.
**Status: OTWARTE — pomiar na RTX otwarty.** Czas na obraz i VRAM na RTX 3060 Ti (720p, 1080p, 4K; bez kafelków i z kafelkami) nie zostały
zmierzone. Decyzja o domyślnym włączeniu w profilu `gpu` i o wartości N jest warunkowa do pomiaru
(`scripts/eksperyment_skala.py --config baseline|profil --per-group 1000 --face-first 1000`).

## Kandydaci na lepszy detektor twarzy niż YuNet 2023mar (2026-12-18, nic nie pobrano ani nie zainstalowano)

**Cel:** recall twarzy ≥ 32 px na WIDER FACE val jak najbliżej 97% (wynik główny wg `docs/zbior_testowy.md`, „Protokół pomiaru”),
rozsądny FPS na RTX 3060 Ti, akceptowalny CPU. **Stan wyjściowy (nasz pomiar, YuNet 2023mar, WIDER val, 200 obrazów, próg 0,5):**
85,4% (n = 759); przy progu 0,05: 91,7%. Zgodne z AP Medium YuNet w `opencv_zoo` (86,6%).
**Zmiana względem A2.1/A2.2 (2026-12-11):** SCRFD i YOLO-face były odrzucone przez licencję wag/AGPL przy założeniu produktu
komercyjnego; teraz GPL/AGPL/NC są dozwolone (projekt akademicki, decyzja właściciela), więc wracają do rozważań.
**Skutek uboczny do zapamiętania:** wybór któregokolwiek z poniższych zamyka drogę do komercyjnego wdrożenia bez ponownego licencjonowania.

Źródła (czytane 2026-12-18, tylko strony i pliki tekstowe; wagi nie pobierano): `opencv_zoo` (README i `LICENSE` katalogu YuNet),
`deepinsight/insightface` (README, `detection/scrfd/README.md`, `detection/retinaface/README.md`, `python-package/README.md`),
`biubug6/Pytorch_Retinaface` (README, `LICENSE.MIT`), `deepcam-cn/yolov5-face` (README, `LICENSE`, `export.py`),
`derronqi/yolov8-face` i `derronqi/yolov7-face` (README, plik licencji), `akanametov/yolo-face` (plik licencji), `ultralytics/ultralytics` (`LICENSE`).
Liczby WIDER FACE to AP **z publikacji/README autorów** (nie recall; patrz uwaga niżej), przy pojedynczej skali, zwykle VGA (dłuższy bok 640).

### Licencje (kod i wagi)

| Kandydat | Licencja kodu | Licencja wag | Status |
|---|---|---|---|
| YuNet `2023mar` / `2026may` (`opencv_zoo`) | MIT (`LICENSE` katalogu, „Copyright (c) 2020 Shiqi Yu”; README: „All files in this directory are licensed under MIT”) | MIT (jak wyżej); dane treningowe WIDER FACE (CC-BY-NC-ND wg właściciela projektu) | **potwierdzone** (wzmianka o WIDER: jak w poprzednich wpisach, niepotwierdzona w plikach) |
| SCRFD (`insightface/detection/scrfd`) | MIT (README `insightface`: „The code of InsightFace is released under the MIT License”) | **tylko badania niekomercyjne** („The training data containing the annotation (and the models trained with these data) are available for non-commercial research purposes only”; `python-package`: „pretrained models ... non-commercial research only”) | **potwierdzone** (z README; plik `LICENSE` w głównym katalogu nie został odczytany: adres raw dał 404). Paczki modeli (np. `buffalo_l`, zawiera detektor SCRFD-10G) wymagają kontaktu w sprawie licencji (README, uwaga z 2025-11-24) |
| RetinaFace, `biubug6/Pytorch_Retinaface` | MIT (`LICENSE.MIT`) | **niepotwierdzone**: README nie podaje licencji wag (Google Drive/Baidu), trenowane na WIDER FACE | kod potwierdzony, wagi niepotwierdzone |
| RetinaFace, `insightface/detection/retinaface` (MXNet, R50) | MIT | niekomercyjne (polityka insightface, j.w.) | potwierdzone z README |
| YOLOv5-face (`deepcam-cn`) | GPL-3.0 (plik `LICENSE`, nagłówek sprawdzony) | **niepotwierdzone**: README nie mówi o licencji wag (Baidu/Google Drive) | kod potwierdzony, wagi niepotwierdzone |
| YOLOv7-face (`derronqi`) | GPL-3.0 (plik `LICENSE.md`, nagłówek sprawdzony) | niepotwierdzone (Google Drive/Baidu) | kod potwierdzony, wagi niepotwierdzone |
| YOLOv8-face (`derronqi`) | GPL-3.0 (plik `LICENSE`, nagłówek sprawdzony); oparty na `ultralytics`, którego `LICENSE` to **AGPL-3.0** | niepotwierdzone (Google Drive) | kod potwierdzony; relacja GPL-3.0 repo ↔ AGPL-3.0 Ultralytics niewyjaśniona |
| `akanametov/yolo-face` | GPL-3.0 (nagłówek pliku `LICENSE`); README to ogólny README Ultralytics (nic o wagach twarzy) | niepotwierdzone | **pominięty**: README nie opisuje wag ani wyników |

### Dane techniczne i wyniki WIDER FACE val (AP Easy / Medium / Hard, %, z README autorów)

| Kandydat | Wagi ONNX | Wejście / dynamiczne | Easy / Medium / Hard | Złożoność | Szac. FPS RTX 3060 Ti / CPU (**niezmierzone**) | Główne ryzyka |
|---|---|---|---|---|---|---|
| YuNet `2023mar` (nasz stan) | gotowy ONNX (mamy) | 640×640 stałe; README: wykrywa ok. 10–300 px **na tensorze** | zoo: 88,4 / 86,6 / 75,0 (eval Zoo); w README: 83,4 / 82,4 / 70,8 | 0,2 MB | > 300 / 40–100 (A2.1, niezmierzone) | słaby recall małych i niefrontalnych (nasz pomiar 85,4% ≥ 32 px) |
| YuNet `2026may` (`opencv_zoo`) | **potwierdzone: istnieje** (README, lista plików); sprawdzony już 2026-12-12 | **dynamiczne** `[1,3,H,W]` (README, sesja ORT) | te same wagi → **te same** AP | 0,2 MB | j.w.; koszt rośnie z polem obrazu | brak zysku z samej zmiany pliku; wymaga dekodera pod zmienną siatkę. Wcześniej oceniony i niepodmieniany |
| SCRFD-10G (KPS: `SCRFD_10G_KPS`) | pliki `.pth` (OneDrive); ONNX przez `tools/scrfd2onnx.py` (README: „can accept dynamic input as default”) albo wewnątrz paczki `buffalo_l` (**niepotwierdzone** nazwa i adres pliku) | **dynamiczne** (README); test na VGA | 95,16 / 93,87 / 83,05 (10G); 95,40 / 94,01 / 82,80 (10G_KPS) | 3,86 M par., 9,98 GFLOPs; VGA: 4,9 ms (README, platforma **niepodana**) | GPU ok. 150–300 (ORT CUDA, szac.) / CPU ok. 15–40 na VGA (szac.) | wagi tylko badawcze; konwersja wymaga starego `mmcv-full` (1.2.6/1.3.3); paczka `buffalo_l` wymaga kontaktu licencyjnego |
| SCRFD-34G | j.w. | dynamiczne | 96,06 / 94,92 / 85,29 | 9,80 M, 34,13 GFLOPs; 11,7 ms VGA | GPU 100–200 / CPU 5–15 | j.w.; wolniejszy na CPU |
| SCRFD-2.5G / 0.5G | j.w. | dynamiczne | 93,78 / 92,16 / 77,87; 90,57 / 88,12 / 68,51 | 2,53 / 0,508 GFLOPs; 0,5G: 28,3 ms/VGA na 1 wątku CPU (README, **potwierdzone**) | GPU > 300 / CPU 30–100 | słabsze Medium; przydatne tylko jako wariant „lekki” |
| RetinaFace R50 (insightface, MXNet) | **brak ONNX w README**; wagi Baidu/Google Drive; konwersja MXNet→ONNX trzeba zrobić samemu | zależnie od eksportu | 96,5 / 95,6 / 90,4 (README insightface); Pytorch R50: 94,82 / 93,84 / 89,60 (README biubug6, skala jak MXNet) | 29,5 M par., 37,6 GFLOPs (tabela SCRFD) | GPU 60–150 / CPU 2–6 | wagi niekomercyjne/niepotwierdzone, brak gotowego ONNX, ciężki na CPU; „najlepszy model wstrzymano” (README) |
| RetinaFace MobileNet0.25 (biubug6) | brak ONNX (eksport własny) | j.w. | 88,67 / 87,09 / 80,99 (VGA-like) | 0,44 M par., 0,8 GFLOPs | GPU > 300 / CPU 30–80 | AP Medium zbliżone do YuNet: **bez sensu jako ulepszenie** |
| YOLOv5-face s / m / l (`deepcam-cn`) | `export.py` → ONNX (opset 12); **`--dynamic` otwiera tylko oś batch**, wymiary H×W stałe (z kodu); wagi Baidu/Google Drive | 640 domyślnie (`--img_size H W` przy eksporcie) | s 94,33 / 92,61 / 83,15; m 95,30 / 93,76 / 85,28; l 95,78 / 94,30 / 86,13 | m: 21,1 M par., 18,1 GFLOPs; TensorRT FP16 na RTX 2080 Ti (README, **potwierdzone**): s 2,2 ms, m 3,3 ms, l 4,5 ms | GPU 200–400 (m, TRT) lub 100–200 (ORT, szac.) / CPU 5–15 (m) | GPL-3.0; wagi niepotwierdzone; stałe wejście |
| YOLOv7-face (`derronqi`) | wagi Google Drive/Baidu; ONNX **niepotwierdzone** (są zewnętrzne demo ONNX Runtime) | 640 (w6: 960/1280) | yolov7 96,9 / 95,5 / 88,0 (103 GFLOPs); yolov7-tiny 94,7 / 92,6 / 82,1; yolov7s 94,8 / 93,1 / 85,2; w6+TTA 1280: 96,9 / 95,8 / 90,4 | 103,4 GFLOPs (pełny) | GPU 40–100 / CPU 0,5–2 | ciężki; GPL-3.0; wagi niepotwierdzone |
| YOLOv8-face (`derronqi`) | wagi tylko dla n, lite-t, lite-s (Google Drive); **s i m: brak linków** (README „-”); ONNX przez eksport Ultralytics (**niepotwierdzone** dla tego forka) | 640 (eksport z `dynamic` w Ultralytics: **niepotwierdzone**) | n 94,6 / 92,3 / 79,6; s 96,1 / 94,2 / 83,1 (brak wag); m 96,6 / 95,0 / 84,7 (brak wag) | n ok. 8,7 GFLOPs (COCO) | GPU 200+ / CPU 10–25 | najlepsze AP „s/m” bez dostępnych wag; AGPL/GPL |

**Uwaga o metryce.** AP z publikacji nie jest naszym recallem. Podzbiory WIDER: Easy ≈ twarze > 50 px, Medium ≈ > 30 px, Hard ≈ > 10 px
(definicja z benchmarku, z pamięci, **niepotwierdzona w pobranych plikach**), więc nasz próg ≥ 32 px odpowiada mniej więcej AP Medium. Najlepsze
publikowane AP Medium to 94–96% (SCRFD-34G 94,9; YOLOv8m 95,0 bez wag; RetinaFace-R50 95,6; YOLOv7-face 95,5), więc **97% recall przy progu pewności
używanym w produkcji jest poza zasięgiem wszystkich kandydatów**; realny cel to 92–94% przy progu 0,3–0,5 (recall przy niskim progu bywa wyższy niż AP, nasz YuNet: 85,4% → 91,7% przy 0,5 → 0,05,
kosztem precision). Zysk, który da się osiągnąć: ok. +7 do +9 pkt względem YuNet (AP Medium 86,6 → 93,9 dla SCRFD-10G).

### Plan eksperymentu (do zatwierdzenia; do czasu zgody nic nie jest pobierane)

1. **Zbiory:** WIDER FACE val, ten sam podzbiór 500 obrazów (`run_detectors.py --dataset wider_face_val --limit 500`, ziarno 42; sprawdzić, że 200 obrazów z
   poprzedniego pomiaru jest jego podzbiorem), oraz PP4AV `dev` (1 331 obrazów, bez fisheye). `test` PP4AV tylko raz, na końcu, dla wybranego modelu.
2. **Protokół** wg `docs/zbior_testowy.md`: `eval_detections.py --protocol` (recall IoU 0,5, pokrycie ≥ 50%, precision; wysokość ≥ 32 px dla WIDER
   i ≥ 24/48 px dla PP4AV, koszyki rozmiaru, 95% przedział Wilsona); wynik dla wszystkich rozmiarów drugorzędny. Próg pewności wybierany **na części dev**
   (maks. F1), raportowany na części test; dodatkowo tabela progów 0,05–0,8.
3. **Warianty każdego modelu:** (a) jeden przebieg na obrazie przeskalowanym tak, jak dziś (limit wysokości z profilu), (b) przebieg w natywnej rozdzielczości
   (tylko modele z dynamicznym wejściem), (c) kafelki 640×640 z zakładką 25% i przebiegiem globalnym (`face_tiles`, ten sam silnik scalania co dziś).
4. **Pomiar kosztu (profil `gpu`, RTX 3060 Ti, ORT CUDA; oraz CPU laptopa):** ms/obraz (mediana i średnia, po rozgrzewce), liczba kafelków, VRAM szczytowy
   (`nvidia-smi`), osobno dla 720p, 1080p, 4K (klatki syntetyczne lub przeskalowane z PP4AV), w logu `perf`.
5. **Kandydaci w kolejności:** (0) YuNet 2023mar jako punkt odniesienia, (1) **SCRFD-10G**, (2) YOLOv5m-face, (3) opcjonalnie SCRFD-34G jako sufit tej rodziny.
   RetinaFace-R50 i YOLOv7-face tylko jeśli (1) i (2) nie dadzą ≥ +5 pkt. YOLOv8-face odpada (brak wag dla s/m).
6. **Środowisko:** nowy, osobny venv w katalogu tymczasowym (bez zmian w `.venv` repo i bez instalacji globalnych); wagi do katalogu tymczasowego poza repo
   z zapisem SHA-256; adaptery modeli tylko w skrypcie eksperymentu (`scripts/`), **bez zmian w `src/vision/detectors.py`** do czasu decyzji.
7. **Kryterium decyzji (ustalone przed pomiarem):** model jest wart wdrożenia, gdy recall (IoU 0,5) ≥ 32 px na WIDER 500 jest o ≥ 5 pkt wyższy niż YuNet
   (przy tym samym wariancie kafelków) **i** koszt na RTX mieści się w budżecie czasu (cel: 1080p ≤ 100 ms/klatka dla twarzy, łącznie z tablicami ≤ 15 s opóźnienia RTSP po
   uwzględnieniu N), a na CPU `dev` nie pogarsza się o więcej niż 3× (inaczej zostaje YuNet w `dev`, a nowy model tylko w `gpu`).

### Rekomendacja: **SCRFD-10G (wariant bez punktów charakterystycznych, `SCRFD_10G`) jako kandydat do próby**

- Najlepszy stosunek AP Medium/Hard do kosztu wśród kandydatów z **potwierdzonym** dynamicznym wejściem (README SCRFD) i potwierdzonymi wynikami
  (93,87 Medium, 83,05 Hard przy 10 GFLOPs; YuNet: 86,6 / 75,0). Dynamiczne wejście pozwala przetestować wariant (b) bez kafelków.
- Licencja wag (tylko badania) jest do zaakceptowania w projekcie akademickim; **wpisana jako ograniczenie**.
- Ryzyka: (1) pozyskanie ONNX: albo konwersja `scrfd2onnx.py` (stary `mmcv-full`, kłopotliwa instalacja), albo wyciągnięcie `det_10g.onnx` z paczki `buffalo_l`
  (licencja paczki wymaga kontaktu; niepotwierdzone, czy to ten sam plik); (2) własny dekoder (anchory dla strides 8/16/32, bez zależności od `insightface`);
  (3) wyniki AP z README dotyczą VGA, a nie naszych materiałów.
- Plan B: **YOLOv5m-face** (GPL-3.0; potwierdzony eksport ONNX, TensorRT FP16 3,3 ms na RTX 2080 Ti, AP Medium 93,76), gdy z SCRFD nie uda się zdobyć ONNX.

**Status: eksperyment wykonany 2026-12-19** (zakres zatwierdzony przez użytkownika). Wyniki poniżej. Nic nie wdrożono; `src/vision/detectors.py` bez zmian.

## 2026-12-19 · Eksperyment: YuNet 2023mar vs SCRFD-10G (laptop CPU, bez wdrożenia)

Zakres: kandydaci (0) YuNet 2023mar i (1) SCRFD-10G. YOLOv5m-face pominięty, bo ONNX SCRFD zdobyto w mniej niż 2 h.
Środowisko: osobny venv w `%TEMP%\anon-face-det-exp` (`.venv` projektu bez zmian, bez instalacji globalnych).
Wagi poza repo. Detektor w `src/` bez zmian; adapter SCRFD tylko w `scripts/eksperyment_detektora.py`.

### Wagi

| Model | Plik | Źródło | SHA-256 | Licencja wag |
|---|---|---|---|---|
| YuNet 2023mar | `face_detection_yunet_2023mar.onnx` (232 589 B) | `opencv/opencv_zoo` (kopia z `models/` projektu) | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` | MIT (Zoo); WIDER FACE CC-BY-NC-ND |
| SCRFD-10G | `det_10g.onnx` (16 923 827 B) | `https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip` | `5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91` | **tylko badania niekomercyjne** |

Paczka `buffalo_l` zawiera wariant SCRFD-10GF z punktami charakterystycznymi (9 wyjść ONNX). Punkty są ignorowane; używane są ramki i wyniki.
Wejście ONNX dynamiczne `[1, 3, ?, ?]`. SHA-256 archiwum zip: `80ffe37d8a5940d59a7384c201a2a38d4741f2f3c51eef46ebb28218a7b0ca2f`.

### Protokół

- WIDER FACE val: 500 obrazów, ziarno 42 (`--limit 500`). Próbka 200 z pomiaru 2026-12-17 **nie jest** podzbiorem tej 500 (wspólnych 143): `apply_limit` losuje osobno przy innym limicie.
- PP4AV `dev`: 1331 obrazów, bez fisheye. PP4AV `test` raz, tylko dla wybranego modelu.
- Profil `gpu` (limit wysokości 2160), urządzenie CPU. Próg ufności: maks. F1 na części `dev` próbki WIDER, twarze ≥ 32 px, IoU 0,5.
- Wariant (a) jeden przebieg po limicie wysokości i letterboksie 640; (b) natywna rozdzielczość (tylko SCRFD); (c) kafelki 640, zakładka 25%, przebieg globalny.
- Koszt ms/obraz i VRAM: nie mierzony na laptopie. Skrypt na RTX: `scripts/eksperyment_detektora.py bench --device cuda --profile gpu` (nie uruchamiany).

### Wynik

Pełne liczby: `docs/pomiary/2026-12-19_laptop-cpu_detektor_twarzy_eksperyment.json`.

| model | wariant | recall ≥ 32 px (WIDER) | recall ≥ 24 px (PP4AV dev) | precision | ms/obraz | decyzja |
|---|---|---|---|---|---|---|
| YuNet 2023mar | a | 79,4% (1447/1822), próg 0,6 | 16,1% | 92,4% | niezmierzono | odniesienie |
| SCRFD-10G | a | 91,5% (1668/1822), próg 0,4 | 40,0% | 95,4% | niezmierzono | +12,1 pkt vs YuNet a; koszt RTX niezmierzony; **nie wdrażać** |
| SCRFD-10G | b | 90,5% (1648/1822), próg 0,4 | 62,5% | 95,1% | niezmierzono | YuNet bez wariantu b; koszt RTX niezmierzony; **nie wdrażać** |
| YuNet 2023mar | c | 78,3% (1427/1822), próg 0,6 | 22,7% | 92,0% | niezmierzono | odniesienie przy kafelkach |
| SCRFD-10G | c | 88,9% (1619/1822), próg 0,5 | 54,8% | 96,7% | niezmierzono | +10,5 pkt vs YuNet c; koszt RTX niezmierzony; **nie wdrażać** |

Kolumna precision to WIDER ≥ 32 px. Precision PP4AV dev ≥ 24 px: YuNet a 71,5%, SCRFD a 62,6%, SCRFD b 57,6%, YuNet c 65,7%, SCRFD c 64,5%.

Kryterium z punktu 7: przy tym samym wariancie kafelków SCRFD-10G ma ≥ 5 pkt recallu więcej niż YuNet (a: +12,1; c: +10,5). Warunek kosztu na RTX **nie jest sprawdzony**, więc model nie jest dopuszczony do wdrożenia.

Cel 97% recall ≥ 32 px nadal nieosiągnięty (najlepiej 91,5%). Na części `test` próbki WIDER: YuNet a 78,0%, SCRFD a 90,6%.

Wybrany model do jednorazowego PP4AV test: **SCRFD-10G, wariant a** (najwyższy recall WIDER). PP4AV test, próg 0,4: recall ≥ 24 px **34,7%** (133/383), precision 49,0% (75/153); wszystkie rozmiary (drugorzędny) recall 17,9% (449/2507). To powyżej historycznego YuNet na teście PP4AV (11,5% wszystkich rozmiarów przy progu 0,5), ale protokół i próg są inne, a YuNet na tym teście nie był ponownie liczony.

Wariant b ma wyraźnie wyższy recall PP4AV dev (62,5%), przy nieco niższym WIDER niż wariant a. Wybór wariantu do ewentualnego wdrożenia zostaje po pomiarze kosztu na RTX.

Licencja SCRFD zamyka drogę do wdrożenia komercyjnego bez nowego licencjonowania wag.

**Status na zamknięcie tygodnia 3 (2026-12-19): propozycja, czeka na zatwierdzenie.** Koszt na RTX niezmierzony. Detektor w `src/` bez zmian.
