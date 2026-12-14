# System anonimizacji audio-wideo

Pipeline w Pythonie, który z plików (MP4/MOV, MP3) i strumienia RTSP usuwa twarze, tablice rejestracyjne,
tekst w kadrze, wypowiadane dane osobowe i głos. Pseudonimizacja jest odwracalna (zaszyfrowane lokalnie
fragmenty oryginału), a wynik przechodzi przegląd redaktora przed publikacją. Interfejs użytkownika jest po polsku.

Stan prac i znane problemy: `STATUS.md`. Kontrakty między modułami: `CONTRACTS.md`.

> Komendy w tym pliku oznaczone „niesprawdzone” nie były uruchamiane w tym repozytorium.

## Wymagania

- Python 3.11 lub nowszy (sprawdzone na 3.13), `pip`.
- FFmpeg i ffprobe na `PATH` (`ffmpeg -version`). Pakiet nie wchodzi do zależności pip.
- Laptop: dowolny procesor, bez GPU (profil `dev`).
- Maszyna z GPU (profil `gpu`): karta NVIDIA (docelowo RTX 3060 Ti, 8 GB VRAM) ze sterownikiem CUDA
  zgodnym z zainstalowanym `onnxruntime-gpu` (niesprawdzone na GPU).

## Instalacja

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
| `audio` | `faster-whisper`, `ctranslate2` (WAV przez bibliotekę standardową; MP3 przez FFmpeg na `PATH`) |
| `cpu` | `onnxruntime` |
| `gpu` | `onnxruntime-gpu` (wyklucza się z `cpu`; nie instaluj obu) |
| `dev` | `pytest`, `ruff`, `mypy`, `httpx`, `types-PyYAML` |

Laptop (CPU):

```powershell
pip install -e ".[dev,vision,audio,cpu]"
```

Maszyna z RTX (GPU):

```powershell
pip install -e ".[dev,vision,audio,gpu]"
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

Modele pobierz raz (potrzebny internet): `python scripts/download_models.py --profile dev` (YuNet + Whisper base)
albo `--profile gpu` (YuNet + Whisper small) do `models/`; skróty SHA-256 są w `docs/decyzje.md`. Potem
`$env:ANON_AUDIO_MODEL_DIR = "models"`. *Profile `dev` i `gpu` sprawdzone.* **Uwaga:** `download_models.py` pobiera YuNet z
`raw.githubusercontent.com`, które zwraca wskaźnik Git LFS (131 B) zamiast pliku, więc skrót się nie zgadza (zgłoszone w
`STATUS.md`). Obejście: `https://media.githubusercontent.com/media/opencv/opencv_zoo/<commit>/models/face_detection_yunet/face_detection_yunet_2023mar.onnx`
do `models/` (skrót zgodny z tabelą), potem ponownie skrypt (Whisper small).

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
| `ANON_MASTER_PASSPHRASE` | hasło główne, z którego wyprowadzany jest klucz AES-256-GCM (nigdy do repo) |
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

Serwer API z atrapą GUI (niesprawdzone w tej konfiguracji):

```powershell
uvicorn api.main:app --app-dir src --reload
```

Upload (`POST /jobs`, multipart z polami `file` i `config`): tylko MP4, MOV i MP3; limit `max_upload_bytes`
z `config/profiles.yaml` (domyślnie 2 GiB, 413 `file_too_large`); zdjęcia reportera w `config.reporter_photos` to
same nazwy plików z katalogu `reporter_photos_dir` profilu. Przetwarzanie to na razie atrapa (postęp z czasu,
pole `warnings` w `GET /jobs/{id}`). *Sprawdzone testami `tests/api` (281 zaliczonych razem z `tests/test_config.py`);
GUI jest jeszcze niezgodne z tym API (patrz `STATUS.md`).*

Interfejs: `http://127.0.0.1:8000/static/index.html`. Inne skrypty: `scripts/make_samples.py` (próbki),
`scripts/run_detectors.py`, `scripts/bench_gpu.py`, `scripts/bench_audio.py`, `scripts/eval_wer.py`.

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
$env:ANON_AUDIO_MODEL_DIR = "models"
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
  (`pip install -e ".[dev,vision,audio,cpu]"`) w aktywnym venv (`python -c "import sys; print(sys.prefix)"`).
- `ffmpeg` / `ffprobe` nie znaleziony: dodaj katalog FFmpeg do `PATH` i otwórz nowe okno PowerShell (`where.exe ffmpeg`).
- `onnxruntime` nie widzi CUDA: patrz procedura w sekcji Instalacja (usuń CPU-owy `onnxruntime`); niesprawdzone na GPU.
- `pip check` zgłasza konflikt `onnxruntime` kontra `onnxruntime-gpu`: zainstalowano oba extras `cpu` i `gpu`; wybierz jeden.
- `Execution of scripts is disabled` przy aktywacji venv: `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.
- Błąd `ConfigError` z modułu security: ustaw `ANON_SECURITY_DIR` i `ANON_MASTER_PASSPHRASE`.
