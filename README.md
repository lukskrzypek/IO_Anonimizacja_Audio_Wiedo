# System anonimizacji audio-wideo

Pipeline w Pythonie, który z plików (MP4/MOV, MP3) i strumienia RTSP usuwa twarze, tablice rejestracyjne,
tekst w kadrze, wypowiadane dane osobowe i głos. Pseudonimizacja jest odwracalna (zaszyfrowane lokalnie
fragmenty oryginału), a wynik przechodzi przegląd redaktora przed publikacją. Interfejs użytkownika jest po polsku.

Stan prac i znane problemy: `STATUS.md`. Kontrakty między modułami: `CONTRACTS.md`.

Gałąź robocza A: `a/tydzien-3`. Tagi tygodnia 2: `tydzien-2-przed-naprawa` (`b254e66`) i `tydzien-2-po-naprawie` (merge `8465733`).

> Komendy w tym pliku oznaczone „niesprawdzone” nie były uruchamiane w tym repozytorium.

## Wymagania

- Python 3.11 lub nowszy (sprawdzone na 3.13), `pip`.
- FFmpeg i ffprobe na `PATH` (`ffmpeg -version`). Pakiet nie wchodzi do zależności pip.
- Laptop: dowolny procesor, bez GPU (profil `dev`).
- Maszyna z GPU (profil `gpu`): karta NVIDIA (docelowo RTX 3060 Ti, 8 GB VRAM) ze sterownikiem CUDA
  zgodnym z zainstalowanym `onnxruntime-gpu` (niesprawdzone na GPU).

## Szybki start

Z czystego klonu, w PowerShell (5.1 lub 7), w katalogu repozytorium. Wybierz **jedną** ścieżkę:
`cpu` (laptop, profil `dev`) albo `gpu` (komputer z RTX, profil `gpu`). Nigdy obu w jednym venv.
Potrzebne: Python 3.11 lub nowszy (sprawdzone na 3.13), launcher `py`, FFmpeg z `ffprobe` na `PATH` (`winget install Gyan.FFmpeg`), internet w kroku 3.

**1. Środowisko wirtualne**

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

**2. Instalacja** (jedna komenda)

```powershell
pip install -e ".[dev,vision,audio,plates,cpu]"    # laptop (profil dev)
pip install -e ".[dev,vision,audio,plates,gpu]"    # komputer z RTX (profil gpu)
```

Tylko ścieżka RTX: `faster-whisper` dociąga CPU-owy `onnxruntime`, który psuje `onnxruntime-gpu`. Zaraz po instalacji:

```powershell
pip uninstall -y onnxruntime
pip install --force-reinstall --no-deps onnxruntime-gpu==1.32.0
```

Na RTX potrzebny jest też sterownik NVIDIA z CUDA 12 i cuDNN 9 (niesprawdzone na GPU). Ścieżka `cpu` nie wymaga niczego więcej.

**3. Modele** (jednorazowo, idempotentnie: ponowne uruchomienie niczego nie pobiera)

```powershell
python scripts/download_models.py --profile dev    # laptop
python scripts/download_models.py --profile gpu    # RTX
```

Na końcu skrypt wypisuje podsumowanie i zmienne do ustawienia; wklej je do sesji, np.:

```powershell
$env:APP_PROFILE = "dev"                               # albo "gpu"
```

`ANON_AUDIO_MODEL_DIR` jest opcjonalna: bez niej moduł audio używa `<korzeń repo>/models`, jeśli ten katalog
istnieje; jawna zmienna ma pierwszeństwo. `scripts/doctor.py` sprawdza też, że pliki `.md/.py/.yaml/.json/.js/.html/.css`
są w UTF-8 bez BOM (lista błędnych plików w raporcie).

**4. Preflight**

```powershell
python scripts/doctor.py
```

Każda pozycja to `OK`, `BRAK` (krytyczne, kod wyjścia 1) albo `UWAGA`; przy braku skrypt podaje dokładną komendę naprawy.
Przed dalszymi krokami powinno być `0 BRAK`. Tego samego `doctor.py` woła `scripts\check.ps1`.

**5. Konto i uruchomienie**

```powershell
$env:ANON_SECURITY_DIR = "storage"
$env:ANON_MASTER_PASSPHRASE = "<własne hasło główne, min. 10 znaków>"
python scripts/create_user.py --login redaktor1       # pyta o hasło, wypisuje sekret TOTP
python scripts/make_samples.py                        # próbki do data/samples/
python -m core.pipeline data/samples/sample_720p.mp4 data/output/sample_720p_anon.mp4 --scope face audio
python scripts/run_server.py                          # pyta o hasło główne; GUI: http://127.0.0.1:8000/
```

Szczegóły i opis extras niżej. Przy problemach: `python scripts/doctor.py` mówi, co naprawić.

## Szybki start dla demo

Pokaz na nagraniach prowadzącego (`data/samples/video1.*`, `video2.*`, poza repo). Pełny scenariusz: `docs/demo.md`.
Katalogi pokazu (`data/demo-runtime/`, `data/demo-test/`; w środku `jobs/`, `security/`, `logs/`, `live/`) są w `.gitignore`.

```powershell
python scripts/prepare_demo.py          # konta editor/authorized, doctor, komendy startu; sekrety tylko w pliku lokalnym
python scripts/precompute_demo.py       # na noc: oba nagrania przez API do stanu review (wznawianie po przerwaniu)
python scripts/demo_check.py            # pre-flight: modele, ffmpeg, miejsce, konta, nagrania, port, zegar 2FA
```

`prepare_demo.py` nie nadpisuje istniejących kont bez `--force`. `precompute_demo.py --fresh` wysyła nagrania od zera.
`--input` i `--data-dir` (KORZEŃ próby, np. `data/demo-test/`) służą do próby; `--dry-run` nic nie wysyła.
Na CPU pełne video1 trwa ok. 28 min, video2 ok. 77 min — na żywo podczas pokazu tylko klip ok. 10 s z zakresem audio
(`data/demo-runtime/live/live_10s.mp4`). Start serwera na prawdziwych danych: katalogi z `prepare_demo.py`, potem
`python scripts/run_server.py` (hasło przez `getpass`, bez `--no-prompt`), GUI `http://127.0.0.1:8000/`.

*Sprawdzone 2026-12-19: `prepare_demo.py` (konta pominięte przy ponownym uruchomieniu, doctor 0 BRAK, sekrety nie w konsoli),
`precompute_demo.py --dry-run` (video1/video2, ścieżka pliku z hasłem, `git check-ignore`).
`precompute_demo.py` na pełnych nagraniach w tej sesji nie był uruchamiany (ok. 1,5–2 h na CPU).
Próba `--input` / `--data-dir data/demo-test` sprawdzona testem z atrapą klienta, nie na prawdziwym workerze.*

## Instalacja (szczegóły)

Zawsze w osobnym środowisku wirtualnym (PowerShell). Na laptopie venv powstaje z extra `cpu`,
na komputerze z RTX z extra `gpu` — nigdy z obu w tym samym środowisku:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

Extras (`pyproject.toml`):

| Extra | Zawartość |
|---|---|
| `vision` | `opencv-python-headless` (detekcja i maskowanie obrazu) |
| `audio` | `faster-whisper`, `ctranslate2`, `huggingface_hub` (WAV przez bibliotekę standardową; MP3 przez FFmpeg na `PATH`) |
| `plates` | `open-image-models` (tablice) |
| `cpu` | `onnxruntime` |
| `gpu` | `onnxruntime-gpu` (wyklucza się z `cpu`; nie instaluj obu) |
| `dev` | `pytest`, `ruff`, `mypy`, `httpx`, `types-PyYAML` |

Laptop (CPU):

```powershell
pip install -e ".[dev,vision,audio,plates,cpu]"
```

Maszyna z RTX (GPU):

```powershell
pip install -e ".[dev,vision,audio,plates,gpu]"
```

### Procedura dla GPU (sprawdzona na RTX 3060 Ti, 2026-12-14)

`faster-whisper` deklaruje zależność od CPU-owego `onnxruntime` (VAD Silero). `pip` może więc
zainstalować go obok `onnxruntime-gpu`. Oba pakiety zapisują ten sam katalog `onnxruntime/` i wzajemnie się psują.
Po instalacji z extra `gpu` zostaw tylko wariant GPU:

```powershell
pip uninstall -y onnxruntime
pip install --force-reinstall --no-deps onnxruntime-gpu
python -c "import onnxruntime as o; print(o.get_available_providers())"   # oczekiwane: CUDAExecutionProvider
```

Na CPU (sprawdzone, patrz `STATUS.md`) wystarcza extra `cpu`: `import onnxruntime` i VAD z `faster_whisper.vad`
na syntetycznym sygnale.

Sama obecność `CUDAExecutionProvider` na liście **nie wystarcza**: bez bibliotek CUDA ORT po cichu wraca na CPU, a
`ctranslate2` zgłasza błąd dopiero przy pierwszej transkrypcji (`cublas64_12.dll`). Sprawdzone 2026-12-14
(RTX 3060 Ti, sterownik 610.88, `onnxruntime-gpu` 1.32.0, `ctranslate2` 4.9.3) bez instalacji CUDA Toolkit, z kół pip:

```powershell
pip install nvidia-ml-py nvidia-cublas-cu12 nvidia-cudnn-cu12 nvidia-cublas nvidia-cuda-runtime nvidia-cudnn-cu13 nvidia-cufft nvidia-curand nvidia-cuda-nvrtc
$sp = "$PWD\.venv\Lib\site-packages\nvidia"
$env:PATH = "$sp\cu13\bin\x86_64;$sp\cublas\bin;$sp\cudnn\bin;$sp\cuda_nvrtc\bin;$env:PATH"
```

(CUDA 13 dla ORT, CUDA 12 dla `ctranslate2`.) Na tej maszynie `SSLKEYLOGFILE` wskazywał na potok AVG i blokował
pobieranie (`PermissionError`): `Remove-Item Env:SSLKEYLOGFILE` w bieżącej sesji. FFmpeg z WinGet bywa poza
`PATH` w nowej sesji powłoki.

Modele pobierz raz (potrzebny internet): `python scripts/download_models.py --profile dev` (YuNet + detektor tekstu + tablice YOLOv9-t + Whisper base)
albo `--profile gpu` (YuNet + detektor tekstu + tablice YOLOv9-s + Whisper small) do `models/`; skróty SHA-256 są w
`docs/decyzje.md`. `ANON_AUDIO_MODEL_DIR` ustawiaj tylko przy innej ścieżce niż `<korzeń repo>/models`.
*Profil `dev` sprawdzony; `gpu` (Whisper small) niesprawdzony.*

Tablice (FR-04): `pip install -e ".[plates]"` (obok `cpu` albo `gpu`, nie obu naraz), potem pobranie modeli jak wyżej. Bez wag lub pakietu pipeline zgłasza `plates_inactive`. Pomiar czasu: `python scripts/measure_plates.py --machine laptop-cpu` (sprawdzone na CPU); skuteczność niezmierzona.

Tekst w kadrze (zakres `txt`, FR-05): sam detektor bloków (PP-OCRv3 DB, ONNX Runtime), bez odczytu treści.
Pomiar na klatkach syntetycznych: `python scripts/measure_text.py --machine laptop-cpu` (zapis do
`docs/pomiary/`; sprawdzone na CPU, na RTX niesprawdzone). Parametry (`text_*`, `scene_change_*`) w
`config/profiles.yaml`.

## Profile `dev` i `gpu`

Profil wybiera zmienna `APP_PROFILE` (domyślnie `dev`), definicje są w `config/profiles.yaml`.

| Profil | Urządzenie | Modele | Próbki |
|---|---|---|---|
| `dev` | CPU | małe (Whisper tiny/base, lekki detektor) | do 30 s, 720p |
| `gpu` | CUDA / ONNX Runtime | większe | pełne rozdzielczości |

```powershell
$env:APP_PROFILE = "dev"     # albo "gpu"
```

Kod nie zakłada GPU; urządzenie czyta z konfiguracji i przy braku CUDA wraca na CPU.

## Zmienne środowiskowe

Wzór: `.env.example` (plik `.env` nie jest wczytywany automatycznie; ustaw zmienne w sesji PowerShell).

| Zmienna | Znaczenie |
|---|---|
| `APP_PROFILE` | `dev` albo `gpu` |
| `ANON_SECURITY_DIR` | katalog lokalnego magazynu (zaszyfrowane mapowania, konta, log audytowy); w `.gitignore` |
| `ANON_MASTER_PASSPHRASE` | hasło główne (klucz AES-256-GCM, nigdy do repo). `run_server.py` pyta o nie przez `getpass`; zmienna to alternatywa dla testów i skryptów demo |
| `ANON_DATA_DIR` | **jedyny** katalog danych zadań API (domyślnie `data/runtime/`, względne ścieżki od korzenia repo, w `.gitignore`): `jobs/<job_id>/`, `tmp/`, `logs/` |
| `ANON_AUDIO_*` | ustawienia ASR, patrz `src/audio/README.md` |

## Uruchomienie

Jedno zadanie z konsoli (katalog `src` na `PYTHONPATH` albo po `pip install -e .`).
`face` w `--scope` oznacza twarze i tablice. Przy starcie rejestrowane są moduły wideo i audio;
atrapa nie jest cichym sukcesem (wypisane zostają ostrzeżenia, na przykład `plates_inactive`).
Start API (P5) ma wołać to samo (`core.bootstrap.register_all`).

```powershell
$env:PYTHONPATH = "src"
python -m core.pipeline WEJSCIE.mp4 WYJSCIE.mp4 --scope face audio
```

*Sprawdzone: komenda startuje i przy tej samej ścieżce wejścia i wyjścia kończy się kodem 1
z komunikatem po polsku. Pełne przetwarzanie na próbce zależy od wag modeli.*

Konta zakłada się tylko lokalnie skryptem (API nie ma endpointu tworzenia kont):

```powershell
python scripts/create_user.py --login redaktor1 --role editor      # rola: editor (domyślnie) | authorized
python scripts/create_user.py                                      # bez opcji: pyta o login i rolę
```

Skrypt pyta o hasło (min. 10 znaków; getpass, bez echa) i wypisuje sekret TOTP (base32) oraz URI `otpauth://` raz; wymaga `ANON_SECURITY_DIR` i
`ANON_MASTER_PASSPHRASE`. *Sprawdzone testem z atrapą `getpass` (`tests/security/test_create_user_script.py`),
interaktywnie niesprawdzone.*

**Ograniczenie na Windows:** moduł security tworzy pliki z trybem 0600 i katalog z 0700, ale Windows ten tryb
ignoruje (liczy się tylko flaga „tylko do odczytu"). Ochronę zapewniają wtedy uprawnienia NTFS profilu
użytkownika. Katalog `ANON_SECURITY_DIR` trzymaj w profilu użytkownika (nie w katalogu współdzielonym) i nie
nadawaj dostępu innym kontom; szczegóły w `src/security/README.md`.

Serwer API (A4.1a: `POST /jobs` uruchamia prawdziwy pipeline w procesie roboczym):

```powershell
$env:ANON_SECURITY_DIR = "storage"
python scripts/run_server.py                  # pyta o hasło główne (getpass); --host, --port
python scripts/run_server.py --no-prompt      # automatyzacja: hasło tylko z ANON_MASTER_PASSPHRASE
```

Brak hasła albo złe hasło kończy start komunikatem po polsku (kod 2). Hasło nie jest logowane ani
zapisywane; do workera trafia wyłącznie w zmiennej środowiskowej jego podprocesu (nie w argumentach).
Uruchomienie samego `uvicorn api.main:app` nie ustawia hasła (logowanie zwróci 503), więc służy tylko do testów.

Jak to działa: `POST /jobs` zapisuje plik do `<ANON_DATA_DIR>/jobs/<job_id>/input.<ext>` i tworzy rekord
(`job.json`, zapis atomowy) w stanie `queued`. Kolejka w serwerze uruchamia po jednym zadaniu
`python -m src.core.worker <katalog_zadania>` (modele ładuje tylko worker; API zostaje responsywne).
Worker zapisuje postęp etapami (0–100), `warnings` i wynik w `state.json`, detekcje w `detections.json`,
wynik w `output.<ext>`. Błąd to status `error` i `message_pl` (po polsku, bez stosu); stos jest w
`<ANON_DATA_DIR>/logs/worker-<job_id>.log`. Po restarcie serwera `running` staje się `error` („Przerwano.”),
a `queued` wznawiane są po jednym, w kolejności utworzenia; brak pliku wejściowego lub uszkodzony rekord daje `error`.
Render (`POST /jobs/{id}/render`) zwraca 202 i uruchamia workera `python -m src.core.worker <katalog_zadania> --render`: maski są nakładane ponownie na oryginał według aktualnej listy detekcji (bez `rejected`). Po zakończeniu zadanie wraca do `review`, a `preview_stale` jest `false`, gdy wersja detekcji zgadza się z `rendered_version`.

Katalogi (nie mylić):

| Katalog | Co tam jest |
|---|---|
| `ANON_DATA_DIR` (domyślnie `data/runtime/`) | dane zadań: wejście, wynik, stan, detekcje, uploady w toku (`tmp/`), logi workera (`logs/`) |
| `data_dir` z `config/profiles.yaml` (domyślnie `data/`) | tylko pliki tymczasowe pipeline: `data/job-*/` (rozdzielone ścieżki audio/wideo w trakcie przetwarzania, kasowane po jego końcu) |
| `ANON_SECURITY_DIR` (np. `storage/`) | konta, zaszyfrowany magazyn mapowań, log audytowy; **nie może leżeć wewnątrz** `ANON_DATA_DIR` (serwer się wtedy nie uruchomi) |

`python scripts/doctor.py` sprawdza wszystkie trzy (zapis, wolne miejsce, brak plików śledzonych przez git).

Upload (`POST /jobs`, multipart z polami `file` i `config`): tylko MP4, MOV i MP3; limit `max_upload_bytes`
z `config/profiles.yaml` (domyślnie 2 GiB, 413 `file_too_large`); zdjęcia reportera w `config.reporter_photos` to
same nazwy plików z katalogu `reporter_photos_dir` profilu. Upload jest strumieniowy: pomiar
`python scripts/measure_upload.py --size-mb 1024` (2026-12-19, profil `dev`, Windows): przyrost pamięci serwera
1 MB, największe opóźnienie `GET` w trakcie uploadu 0,2 s.
*Sprawdzone 2026-12-19 (profil `dev`): `tests/test_job_queue.py`, `tests/test_upload_stream.py`, `tests/api` (w tym E2E
`tests/api/test_e2e_job.py` z prawdziwym workerem: korekta, render, approve, restore) oraz `python scripts/smoke_api.py` (25 kroków PASS).
GUI jest jeszcze niezgodne z tym API (patrz `STATUS.md`).*

Klip demo (wideo + mowa TTS + napisy, 27,8 s): `python scripts/make_demo_clip.py` tworzy
`data/samples/demo_clip_pl.mp4` i adnotacje; pomiar etapów pipeline: `python scripts/measure_pipeline.py
--machine laptop-cpu` (zapis do `docs/pomiary/`; wymaga modeli z `scripts/download_models.py`;
ASR bierze `<korzeń repo>/models`, gdy `ANON_AUDIO_MODEL_DIR` nie jest ustawiona).
*Sprawdzone 2026-12-14 w profilu `dev`.*

Odzyskiwanie oryginału (A3.3): `run_pipeline(..., job_id="job_<12 hex>")` zapisuje zaszyfrowane fragmenty
spod masek i wyciszeń (`core.save_originals`, `security.save_mapping`), a `core.restore_original(session,
job_id, totp_code)` po `authorize_restore` składa `<nazwa>_restored.<ext>` obok pliku zanonimizowanego.
`POST /jobs/{id}/restore` woła tylko tę funkcję. Pomiar: `python scripts/measure_restore.py --machine
laptop-cpu` (czeka 31 s na nowy kod TOTP). *Sprawdzone testami `tests/test_restore.py` i pomiarem w
profilu `dev` 2026-12-14.*

Interfejs: `http://127.0.0.1:8000/static/index.html`. Inne skrypty: `scripts/make_samples.py` (próbki),
`scripts/run_detectors.py`, `scripts/bench_gpu.py`, `scripts/bench_audio.py`, `scripts/eval_wer.py`.

Demo: `docs/demo.md`, `scripts/prepare_demo.py`, `scripts/precompute_demo.py`, `scripts/demo_check.py`.

Nagrania prowadzącego (`data/samples/video1.mp4`, `video2.mp4`, poza repo): metadane
`python scripts/probe_samples.py`, transkrypcja i zliczenia kategorii PII
`python scripts/transcribe_samples.py`, pomiar pipeline
`python scripts/measure_video_samples.py --machine laptop-cpu`, arkusz kontrolny
`python scripts/review_sheet.py --original ... --result ... --detections ... --out-dir data/samples/public/debug`.
Wyniki z klatkami i transkryptem zostają w `data/samples/public/debug/`.
*Sprawdzone 2026-12-19 w profilu `dev`.*

## Sesja pomiarowa na RTX

Orkiestrator `scripts/rtx_session.py` woła istniejące skrypty w podprocesach (etapy E0–E9 z
`PLAN_TYDZIEN5.md` sekcja 3). Wyniki: `docs/pomiary/rtx_session/<RRRR-MM-DD>/`. Każdy JSON ma
`meta.profil_faktyczny` z linii `ACTUAL_PROFILE` procesu potomnego i kontroli `nvidia-smi`.
Wartość `gpu` pojawia się tylko gdy oba dowody się zgadzają.

```powershell
python scripts/rtx_session.py --dry-run
python scripts/rtx_session.py --quick
python scripts/rtx_session.py --only E0,E1
python scripts/rtx_session.py --skip E7
python scripts/rtx_session.py E3 --force
```

`--dry-run` wypisuje kroki, pliki wejściowe, wolne miejsce i szacunek czasu z wcześniejszych sesji
(albo `nieznany`). `--quick` skraca każdy etap do ok. 1 min i zapisuje w `quick/`, więc nie oznacza
pełnych etapów jako zrobionych. Ukończony krok (`status: ok`) jest pomijany; `--force` liczy od nowa.
Brak CUDA w E0 kończy się kodem != 0 i komendą naprawy.

Etapy pomiarowe (po udanym E0), każdy zapisuje `<etap>/podsumowanie.json` i drukuje wnioski:

- **E1** `bench_gpu.py`: FPS i szczytowy VRAM (NVML) dla twarzy, tablic i tekstu na GPU oraz na CPU
  (`--force-cpu`, te same modele). Alarm, gdy GPU < 2× szybszy od CPU.
- **E2** `ffmpeg_bench.py`: dekodowanie (cuvid kontra CPU) i kodowanie (nvenc kontra libx264) całego
  fragmentu 20 s z `video2` w 720p/1080p/4K. 4K z 1080p to skalowanie syntetyczne (zapisane w wyniku).
  Kopie robocze trafiają do katalogu tymczasowego systemu i są usuwane.
- **E3** `measure_pipeline.py`: 3 rozdzielczości × profile gpu/dev, rozbicie na etapy, średnie i maksima
  GPU-Util/VRAM/CPU z próbkowania co 1 s, RTF i szacunek dla 138 s oraz 30 min, wniosek GPU- albo
  CPU-bound (GPU-Util < 40% przy CPU > 80%).
- **E4** `bench_gpu.py --vram-only`: detektory i Whisper (small, medium, large-v3 w `int8_float16`) w
  dwóch procesach naraz (`naraz_*`) i sekwencyjnie (`sekw_*`), wynik „mieści się w 8 GB: tak/nie”.

- **E5** `eksperyment_skala.py --bench-video`: konfiguracje `baseline` (bez kafelków) i `profil` dla N ∈ {1, 3, 5, 10}
  i 720p/1080p/4K; ms na klatkę (mediana, p95) i szczytowy VRAM karty (pynvml). Zapis po każdym punkcie.
  Dodatkowo krótka próbka PP4AV w obu konfiguracjach.
- **E6** `run_detectors.py` + `eval_detections.py`: PP4AV (dev i test w jednym JSONL, bo próg dobiera się na dev),
  WIDER FACE val i TextOCR, każdy z kafelkami (`profile`) i bez (`off`). Próg zapisu 0,05; progi 0,05–0,8
  liczone offline (`*_progi_*`); protokół z `docs/zbior_testowy.md` (koszyki rozmiaru, pokrycie ≥ 0,5).
  JSONL jest wznawialny co obraz, a log kroku rośnie na bieżąco. Tabela per zbiór/typ/konfiguracja: `E6/tabela.md`.
  `--force` powtarza krok, ale używa już zapisanych obrazów z JSONL; żeby liczyć od zera, skasuj plik `.jsonl`.
- **E7** `eval_wer_fleurs.py` na FLEURS pl i en (test): base, small, medium, large-v3 w `int8_float16`. WER surowy i
  znormalizowany (normalizator z `src/audio/wer.py`), RTF, szczytowy VRAM. Krok `modele` woła
  `download_models.py --profile gpu --whisper-extra base,medium,large-v3` (przypięte rewizje i skróty SHA-256 w
  `docs/decyzje.md`, rozmiary i licencje na wyjściu).
- **E8** pełne nagrania w profilu `gpu`: `measure_video_samples.py` (video2, video1; wideo wynikowe i lista detekcji w
  katalogu tymczasowym poza repo), `measure_restore.py` (czas `restore_original`), `bench_audio.py` 30 min.
  Podsumowanie: czasy etapów, detekcje, liczba i typy warnings.

- **E9** (opcjonalny, domyślnie WYŁĄCZONY: `python scripts/rtx_session.py --only E9`) `eksperyment_detektora.py bench`:
  koszt SCRFD-10G kontra YuNet (warianty a/b/c, 1080p, mediana i VRAM) wg planu w `docs/decyzje.md`; werdykt,
  czy 1080p mieści się w 100 ms. Krok `wagi` sprawdza, że `SCRFD_ONNX` wskazuje plik POZA repo, jego SHA-256
  zgadza się z `docs/decyzje.md`, oraz że środowisko ma CUDA ORT i `nvidia-smi`. Licencja i skrót trafiają do
  `E9/wagi.json`. Brak wag lub środowiska = czytelny komunikat i kod != 0; `bench` wtedy nie rusza.
  Wagi (licencja: tylko badania niekomercyjne) wypakuj z `buffalo_l.zip` (v0.7 insightface) do katalogu poza repo.
Każdy krok zapisuje swój JSON od razu po zakończeniu, a `podsumowanie.json` etapu jest odświeżane po każdym kroku.

*E1–E9 sprawdzone tylko testami z atrapami i `--dry-run` na laptopie; przebieg na RTX niesprawdzony.
Pobranie Whispera medium i large-v3 (`download_models.py --whisper-extra`) niesprawdzone: skróty plików
pobrałem z API Hugging Face, ale samych wag (1,5 GB i 3,1 GB) nie ściągałem.*

Zbiory: PP4AV, WIDER val i TextOCR w `data/samples/public/converted/`; FLEURS w
`data/samples/public/fleurs/<pl_pl|en_us>/test.tsv` oraz `audio/test/`. Modele profilu `gpu` plus
Whisper `medium` i `large-v3` w `models/` (E4 i E7). Wagi SCRFD do E9: tylko przez `SCRFD_ONNX`, poza repo.

Po sesji: `python scripts/rtx_podsumowanie.py [--data RRRR-MM-DD] [--quick] [--narzut-s N]` składa
`docs/pomiary/rtx_podsumowanie_<data>.md` (po polsku): RTF i wąskie gardło, wykonalność RTSP (wzór opóźnienia
L + f·L + N w pliku), WER/RTF/VRAM Whispera, VRAM razem z rekomendacją, kafelki, recall/precision z liczebnością
i przedziałem Wilsona, NVDEC/NVENC oraz listę anomalii. Tylko biblioteka standardowa; sprawdzone testem
`tests/scripts/test_rtx_podsumowanie.py` na przykładowych JSON, na prawdziwych wynikach z RTX niesprawdzone.
*Sprawdzone 2026-12-21 na laptopie (profil `dev`): `--dry-run` oraz testy
`tests/scripts/test_rtx_session.py` i `tests/scripts/test_measure_common.py`. Przebieg `--quick`
i pełne etapy na RTX 3060 Ti: niesprawdzone.*

## Testy i jakość

Zwykłe `pytest` pomija marker `slow` (ładowanie Whispera, scrypt haseł, składanie klipów wideo i MP3)
i na tym laptopie mieści się poniżej minuty. Pełny zestaw, łącznie z pominiętymi:

```powershell
pytest
cmd /c 'pytest -m ""'    # PowerShell 5.1 gubi puste ""; cmd przekazuje je do pytest
```

Szybka bramka (kod wyjścia różny od zera, gdy którykolwiek krok padnie; bez Node wypisuje „pominięto”):

```powershell
.\scripts\check.ps1
.\scripts\check.ps1 -Full    # dodatkowo pytest -m "" oraz python scripts/smoke_api.py
```

`check.ps1` uruchamia `pytest` (bez `slow`), `ruff check .`, `ruff format --check .`, `mypy src`
oraz `node --test tests/gui/logic.test.js`, gdy `node` jest na PATH.

`node --test` (Node 18+; sprawdzone na Node 24) uruchamia testy logiki GUI (`src/gui/logic.js`: walidacja formularza, ostrzeżenia, obsługa kodów restore). Podanie samego katalogu `tests/gui` nie działa w Node 24.

Testy z prawdziwym ASR wymagają zmiennych `ANON_AUDIO_TEST_PL` i `ANON_AUDIO_TEST_EN` (inaczej są pomijane):

```powershell
python scripts/make_speech_samples.py        # syntetyczne nagrania TTS + adnotacje (Windows, System.Speech)
$env:ANON_AUDIO_TEST_PL = "data\samples\speech_pl.wav"; $env:ANON_AUDIO_TEST_EN = "data\samples\speech_en.wav"
cmd /c 'pytest -m "" tests/audio'
python scripts/bench_audio.py data\samples\speech_pl.wav --profile dev --lang pl --repeat 3
python scripts/eval_audio_pii.py data\samples\speech_pl.wav --profile dev --model-dir models   # WER + recall
```

Nagrania TTS **nie są reprezentatywne dla FR-07**: służą do sprawdzenia mechaniki i wstępnych liczb. *Sprawdzone na Windows 11, PowerShell 5.1.*

## Struktura repozytorium

```
src/
  core/      pipeline, walidacja, konfiguracja, typy wspólne
  vision/    detekcja twarzy/tablic/tekstu, maskowanie (src/vision/README.md)
  stream/    RTSP wejście/wyjście
  audio/     ASR, dane osobowe, wyciszanie (src/audio/README.md)
  security/  AES-256-GCM, magazyn, 2FA, log audytowy (src/security/README.md)
  api/, gui/ FastAPI i strony po polsku
config/      profiles.yaml
scripts/     narzędzia (próbki, benchmarki, konta)
tests/       testy jednostkowe
data/samples/ próbki testowe
docs/        decyzje.md, wcag_checklist.md, zbior_testowy.md
```

## Rozwiązywanie problemów

- `pytest` zgłasza `No module named 'cryptography'` albo `faster_whisper`: zainstaluj extras
  (`pip install -e ".[dev,vision,audio,plates,cpu]"`) w aktywnym venv (`python -c "import sys; print(sys.prefix)"`).
- `ffmpeg` / `ffprobe` nie znaleziony: dodaj katalog FFmpeg do `PATH` i otwórz nowe okno PowerShell (`where.exe ffmpeg`).
- `onnxruntime` nie widzi CUDA: patrz procedura w sekcji Instalacja (usuń CPU-owy `onnxruntime`); niesprawdzone na GPU.
- `pip check` zgłasza konflikt `onnxruntime` kontra `onnxruntime-gpu`: zainstalowano oba extras `cpu` i `gpu`; wybierz jeden.
- `Execution of scripts is disabled` przy aktywacji venv: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
- Błąd `ConfigError` z modułu security: ustaw `ANON_SECURITY_DIR` i `ANON_MASTER_PASSPHRASE`.
