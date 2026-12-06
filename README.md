# System automatycznej anonimizacji materiałów audio-wideo

Aplikacja usuwa z nagrań (pliki MP4/MOV/MP3 oraz strumień RTSP) twarze, tablice rejestracyjne, tekst w kadrze, wypowiadane dane osobowe i głos. Pseudonimizacja jest odwracalna (2FA), a wynik można przejrzeć przed publikacją.

Działa konfiguracja profili, walidacja pliku oraz szkielet pipeline (moduły detekcji, audio i bezpieczeństwa są atrapami). Nie ma jeszcze serwera HTTP, GUI, logowania, RTSP ani pobierania modeli.

Komendy instalacji i testów sprawdzono 2026-12-01 na Windows (PowerShell 5.1, Python 3.13.2, czysty `.venv`).

## Wymagania

| Element | Wersja / uwagi |
|---|---|
| Python | 3.11 lub nowszy. Na tej maszynie: `py -3.13` (3.13.2). Polecenia `python3.11` nie ma |
| FFmpeg + ffprobe | w `PATH` (dla profilu `gpu` z NVENC/NVDEC: `ffmpeg -encoders` powinno pokazać `h264_nvenc`) |
| Git | dowolna aktualna wersja |
| GPU (opcjonalnie) | NVIDIA, aktualny sterownik. Bez GPU działa profil `dev` |
| Miejsce na dysku | ok. 5–10 GB na modele i próbki. Sam pakiet `onnxruntime-gpu` to około 160 MB |

## Instalacja

Z katalogu repozytorium, w PowerShell:

```powershell
py -3.13 -m venv .venv
# jeśli aktywacja jest zablokowana: Set-ExecutionPolicy -Scope Process Bypass
.\.venv\Scripts\Activate.ps1

python -m pip install -e ".[dev]"    # pytest, ruff, mypy oraz PyYAML
python -m pip install -e ".[gpu]"    # dodatkowo onnxruntime-gpu (MIT)
copy .env.example .env
```

Odpowiednik bash (`python3.11 -m venv`, `source .venv/bin/activate`, `cp .env.example .env`) jest niesprawdzony na tej maszynie.

W `.env` są `APP_PROFILE` i `DATA_STORE_PATH`. Nie commituj `.env`. Kod nie czyta pliku `.env`: profil bierze ze zmiennej środowiska `APP_PROFILE` (inaczej `dev`). Ścieżki danych są w `config/profiles.yaml`. `DATA_STORE_PATH` jest miejscem na magazyn zaszyfrowany i na razie nic go nie wczytuje.

Pobieranie modeli jest szkieletem: skrypt przyjmuje profil, nic nie ściąga i kończy się kodem 2.

```powershell
python scripts/download_models.py --help
python scripts/download_models.py --profile dev   # kod wyjścia 2
python scripts/download_models.py --profile gpu   # kod wyjścia 2
```

## Profile: `dev` i `gpu`

| Profil | Do czego | Sprzęt | Modele i próbki |
|---|---|---|---|
| `dev` | codzienne programowanie i testy | laptop, CPU | małe modele (na razie nazwy-zaślepki w `profiles.yaml`), próbki ≤ 30 s, 720p |
| `gpu` | testy wydajności, demo, benchmarki | komputer z NVIDIA | większe modele, pełne rozdzielczości do 4K |

Wybór profilu na czas procesu:

```powershell
$env:APP_PROFILE = "dev"
```

Ustawienia: `config/profiles.yaml`. Urządzenie jest polem profilu (`cpu` albo `cuda`). Detekcji jeszcze nie ma, więc sam brak GPU niczego nie przełącza.

## Uruchomienie

### Próbki

`scripts/make_samples.py` zapisuje krótkie pliki H.264 (sprawdzone: 0,2 s, 1280×720 i 1920×1080). Domyślne nazwy to `sample_720p.mp4` i `sample_1080p.mp4`.

```powershell
python scripts/make_samples.py --output data/samples
```

### Pipeline

Nie ma interfejsu wiersza poleceń. `python -m src.core.pipeline` tylko importuje moduł i nic nie przetwarza (kod 0, bez pliku wynikowego). Przebieg na 10-sekundowej próbce jest w `tests/test_pipeline.py` (`run_pipeline`).

Dozwolone pliki wejściowe: MP4/MOV (H.264/H.265) i MP3, długość ≤ 30 min, rozdzielczość 720p–4K. Inne materiały są odrzucane z komunikatem po polsku.

### Konta

`scripts/create_user.py` sprawdza `--login` i `--role` (`editor` albo `authorized`). Nie zakłada konta i nie wypisuje sekretu TOTP. Kończy się kodem 2.

```powershell
python scripts/create_user.py --help
python scripts/create_user.py --login redaktor1 --role editor   # kod wyjścia 2
```

### Serwer HTTP

Nie ma `src/api/main.py`. Poniższe polecenie jest niesprawdzone:

```bash
uvicorn src.api.main:app --reload --port 8000
```

### RTSP i demo GPU

Nie ma `scripts/rtsp_sim.py`, `scripts/prepare_demo.py` ani `scripts/bench_gpu.py`. Podgląd `ffplay rtsp://localhost:8554/out` jest niesprawdzony.

## Testy i jakość kodu

W aktywnym `.venv`. W PowerShell 5.1 nie ma `&&` — każda komenda w osobnej linii.

Bez `ffmpeg` i `ffprobe` na `PATH` testy mediów są pomijane (45 zaliczonych, 20 pominiętych). Z FFmpeg 9.1 na `PATH`: 65 zaliczonych.

```powershell
pytest
ruff check .
ruff format --check .
mypy src
python scripts/eval_detections.py oznaczenia.json wykrycia.json
```

`eval_detections.py` wymaga dwóch plików JSON w formacie `Detection` (`docs/zbior_testowy.md`). Samo `python scripts/eval_detections.py` kończy się kodem 2 i wypisuje pomoc. Na zgodnej parze plików komenda została sprawdzona (kod 0, tabela precision/recall).

Katalogu `tests/security` jeszcze nie ma, więc `pytest tests/security` nie przechodzi.

## Struktura repo

```
src/core/      pipeline, walidacja, konfiguracja
src/vision/    detekcja twarzy, tablic i tekstu (pusty pakiet)
src/stream/    RTSP (pusty pakiet)
src/audio/     ASR, dane osobowe, głos (pusty pakiet)
src/security/  szyfrowanie, 2FA, audyt (pusty pakiet)
src/api/       HTTP (pusty pakiet)
src/gui/       interfejs (pusty pakiet)
config/        profiles.yaml
scripts/       próbki, ewaluacja, szkielety modeli i kont
tests/  data/samples/  docs/
```

## Rozwiązywanie problemów

| Objaw | Co sprawdzić |
|---|---|
| `ffmpeg: command not found` albo pominięte testy mediów | zainstaluj FFmpeg i dodaj do `PATH`; sprawdź `ffmpeg -version` i `ffprobe -version` |
| Aktywacja `.venv` zablokowana | w tej sesji PowerShell: `Set-ExecutionPolicy -Scope Process Bypass`, potem `.\.venv\Scripts\Activate.ps1` |
| Brak `h264_nvenc` | sterownik NVIDIA i wersja FFmpeg z NVENC; na laptopie użyj profilu `dev` |
| `CUDA out of memory` | modele wideo i audio uruchamiaj sekwencyjnie; zmniejsz rozdzielczość detekcji w `config/profiles.yaml`; sprawdź `nvidia-smi` |
| Powolne przetwarzanie na laptopie | w profilu `dev` użyj krótszej próbki (≤ 30 s) i małych modeli |
| Plik odrzucony przy wczytaniu | dozwolone: MP4/MOV (H.264/H.265), MP3; ≤ 30 min; 720p–4K |
| `ModuleNotFoundError` | aktywuj `.venv` i uruchom `python -m pip install -e ".[dev]"` |
| `download_models.py` kończy się kodem 2 | szkielet nic nie pobiera |
| `pytest tests/security` — brak katalogu | testów modułu security jeszcze nie ma |
