# System automatycznej anonimizacji materiałów audio-wideo

Aplikacja usuwa z nagrań (pliki MP4/MOV/MP3 oraz strumień RTSP) twarze, tablice rejestracyjne, tekst w kadrze, wypowiadane dane osobowe
i głos. Pseudonimizacja jest odwracalna (tylko dla osób uprawnionych, z 2FA), a przed publikacją wynik zatwierdza redaktor.
Klient: ReportersWatch Sp. z o.o.

> **Stan po tygodniu 1.** Działa konfiguracja profili, walidacja pliku, szkielet pipeline (atrapy modułów) oraz skrypty próbek i ewaluacji.
> Detekcji, API, GUI, RTSP i kont użytkowników jeszcze nie ma. Sekcje oznaczone „niesprawdzone" albo „od tygodnia N" nie są działającym uruchomieniem.
> Komendy instalacji i testów poniżej sprawdzono 2026-12-01 na Windows (PowerShell 5.1, Python 3.13.2, czysty `.venv`).

## Wymagania
| Element | Wersja / uwagi |
|---|---|
| Python | 3.11 lub nowszy. Na tej maszynie: `py -3.13` (3.13.2). Polecenia `python3.11` nie ma |
| FFmpeg + ffprobe | w `PATH` (dla profilu `gpu` z NVENC/NVDEC: `ffmpeg -encoders` powinno pokazać `h264_nvenc`) |
| Git | dowolna aktualna wersja |
| GPU (opcjonalnie) | NVIDIA, aktualny sterownik; maszyna testowa: RTX 3060 Ti 8 GB. Bez GPU działa profil `dev` |
| Miejsce na dysku | ok. 5–10 GB na modele i próbki. Sam pakiet `onnxruntime-gpu` to około 160 MB |

## Instalacja
Sprawdzone w PowerShell, z katalogu repozytorium:

```powershell
py -3.13 -m venv .venv
# jeśli aktywacja jest zablokowana: Set-ExecutionPolicy -Scope Process Bypass
.\.venv\Scripts\Activate.ps1

python -m pip install -e ".[dev]"    # pytest, ruff, mypy oraz PyYAML
python -m pip install -e ".[gpu]"    # dodatkowo onnxruntime-gpu (MIT); modele jeszcze nie są wybrane
copy .env.example .env
```

Odpowiednik bash (`python3.11 -m venv`, `source .venv/bin/activate`, `cp .env.example .env`) jest **niesprawdzony** na tej maszynie.

W `.env` są `APP_PROFILE` i `DATA_STORE_PATH`. **Nigdy nie commituj `.env`.**
Kod tygodnia 1 nie czyta pliku `.env`. Nazwę profilu bierze ze zmiennej środowiska `APP_PROFILE`
(inaczej `dev`). Ścieżki danych są w `config/profiles.yaml`. `DATA_STORE_PATH` jest miejscem na magazyn modułu security i na razie nic go nie wczytuje.

Pobranie modeli (skrypt jest szkieletem, nic nie ściąga, kończy się kodem 2; właściwe pobranie od tygodnia 2):

```powershell
python scripts/download_models.py --help
python scripts/download_models.py --profile dev   # kod wyjścia 2
python scripts/download_models.py --profile gpu   # kod wyjścia 2
```

## Profile: `dev` i `gpu`
| Profil | Do czego | Sprzęt | Modele i próbki |
|---|---|---|---|
| `dev` | codzienne programowanie i testy | laptop, CPU | małe modele (na razie nazwy-zaślepki w `profiles.yaml`), próbki ≤ 30 s, 720p |
| `gpu` | testy wydajności, demo, benchmarki | komputer z RTX 3060 Ti | większe modele, pełne rozdzielczości do 4K |

Wybór profilu na czas procesu:

```powershell
$env:APP_PROFILE = "dev"
```

Ustawienia profili: `config/profiles.yaml`. Urządzenie jest polem profilu (`cpu` albo `cuda`). W tygodniu 1 nie ma jeszcze detekcji, więc sam brak GPU niczego nie przełącza.

## Uruchomienie aplikacji
Kont użytkowników i serwer HTTP powstaną później (moduł security oraz API). Szkielet `scripts/create_user.py` przyjmuje `--login` i `--role` (`editor` albo `authorized`), nie zakłada konta i nie wypisuje sekretu TOTP. Kończy się kodem 2.

```powershell
python scripts/create_user.py --help
python scripts/create_user.py --login redaktor1 --role editor   # kod wyjścia 2
```

Serwer, logowanie i wczytanie pliku w przeglądarce — **niesprawdzone** (nie ma `src/api/main.py`):

```bash
uvicorn src.api.main:app --reload --port 8000
```

### Szybki test na próbce
`scripts/make_samples.py` działa (sprawdzone: próbki 0,2 s, 1280×720 i 1920×1080). Domyślne nazwy to `sample_720p.mp4` i `sample_1080p.mp4`, nie `test_720p.mp4`.

```powershell
python scripts/make_samples.py --output data/samples
```

Pipeline nie ma interfejsu wiersza poleceń. `python -m src.core.pipeline ...` tylko importuje moduł i nic nie przetwarza (kod 0, bez pliku wynikowego). Przebieg na 10-sekundowej próbce jest w `tests/test_pipeline.py` (`run_pipeline`).

### Transmisja RTSP (od tygodnia 6) — niesprawdzone
Skryptu `scripts/rtsp_sim.py` nie ma.

```bash
python scripts/rtsp_sim.py data/samples/test_1080p.mp4   # niesprawdzone
```

Podgląd `ffplay rtsp://localhost:8554/out` też jest **niesprawdzony**.

### Demo na maszynie z GPU (od tygodnia 4) — niesprawdzone
Skryptu `scripts/prepare_demo.py` i pliku `scripts/demo.md` nie ma.

```bash
python scripts/prepare_demo.py     # niesprawdzone
```

## Testy i jakość kodu
Sprawdzone w aktywnym `.venv`. W PowerShell 5.1 nie ma `&&` — każda komenda w osobnej linii.
Bez `ffmpeg` i `ffprobe` na `PATH` testy mediów są pomijane (tu: 45 zaliczonych, 20 pominiętych). Z FFmpeg 9.1 na `PATH`: 65 zaliczonych.

```powershell
pytest
ruff check .
ruff format --check .
mypy src
python scripts/eval_detections.py oznaczenia.json wykrycia.json
```

`eval_detections.py` wymaga dwóch plików JSON w formacie `Detection` (`docs/zbior_testowy.md`). Samo `python scripts/eval_detections.py` kończy się kodem 2 i wypisuje pomoc. Na zgodnej parze plików komenda została sprawdzona (kod 0, tabela precision/recall).

`pytest tests/security -q` nie przechodzi: katalogu `tests/security` jeszcze nie ma (moduł B).

`python scripts/bench_gpu.py` — **niesprawdzone** (pliku nie ma; benchmarki od tygodnia 6–7).

## Struktura repo
```
src/core/      pipeline, walidacja, konfiguracja (kolejki zadań jeszcze nie ma)
src/vision/    pusty pakiet (twarze, tablice, tekst — od tygodnia 2)
src/stream/    pusty pakiet (RTSP — od tygodnia 6)
src/audio/     pusty pakiet (moduł B)
src/security/  pusty pakiet (moduł B)
src/api/       pusty pakiet (moduł C)          src/gui/   pusty pakiet (moduł C)
config/        profiles.yaml                   scripts/   próbki, ewaluacja, szkielety modeli i kont
tests/  data/samples/  docs/
```

## Dokumenty projektowe
| Plik | Po co |
|---|---|
| `PLAN.md` | plan tygodniowy i zależności |
| `CONTRACTS.md` | interfejsy między modułami (nie zmieniać bez uzgodnienia) |
| `STATUS.md` | aktualny stan, problemy, odstępstwa, pomiary (prowadzi agent) |
| `AGENTS.md` | reguły dla agenta w Cursorze |
| `docs/decyzje.md` | wybrane modele i biblioteki (z licencjami) |
| `docs/zbior_testowy.md` | jak dodawać i oznaczać nagrania testowe |

## Praca w zespole (Git)
- Gałąź `main` jest stabilna. **Nikt nie pushuje do niej bezpośrednio.**
- Każdy pracuje na swojej gałęzi: A `a/<temat>`, B `b/<moduł>` (np. `b/security`), C `c/<moduł>` (np. `c/gui`).
- Zmiany wchodzą przez pull request. Przed PR: `pytest`, `ruff check .` i krótki opis w PR (co zrobiono, co odbiega od paczki lub kontraktu, co jest atrapą).
- Nazwy commitów: `moduł: krótki opis`, np. `security: dodano szyfrowanie AES-256-GCM`.
- B i C zmieniają tylko swoje katalogi (`src/audio` i `src/security` dla B; `src/api` i `src/gui` dla C). Nie edytują `CONTRACTS.md`, `PLAN.md` ani `STATUS.md`.
- Nie commituj: nagrań (poza małymi plikami w `tests/fixtures/`), modeli, `.env`, kluczy, danych użytkowników (patrz `.gitignore`).

## Rozwiązywanie problemów
| Objaw | Co sprawdzić |
|---|---|
| `ffmpeg: command not found` albo pominięte testy mediów | zainstaluj FFmpeg i dodaj do `PATH`; sprawdź `ffmpeg -version` i `ffprobe -version` |
| Aktywacja `.venv` zablokowana | w tej sesji PowerShell: `Set-ExecutionPolicy -Scope Process Bypass`, potem `.\.venv\Scripts\Activate.ps1` |
| Brak `h264_nvenc` | sterownik NVIDIA i wersja FFmpeg z NVENC; na laptopie użyj profilu `dev` |
| `CUDA out of memory` | modele wideo i audio uruchamiaj sekwencyjnie; zmniejsz rozdzielczość detekcji w `config/profiles.yaml`; sprawdź `nvidia-smi` |
| Powolne przetwarzanie na laptopie | to normalne w profilu `dev`; użyj krótszej próbki (≤ 30 s) i małych modeli |
| Błędny kod 2FA | sprawdź zegar systemowy (TOTP zależy od czasu). Logowania jeszcze nie ma |
| Plik odrzucony przy wczytaniu | dozwolone: MP4/MOV (H.264/H.265), MP3; ≤ 30 min; 720p–4K |
| `ModuleNotFoundError` | aktywuj `.venv` i uruchom `python -m pip install -e ".[dev]"` |
| `download_models.py` kończy się kodem 2 | tak ma szkielet do tygodnia 2; modeli jeszcze nie pobiera |
| `pytest tests/security` — brak katalogu | testy security doda moduł B |
