# STATUS.md – dziennik projektu anonimizacji audio-wideo

> Skrót stanu. Pełny dziennik do 2026-12-12: `docs/archiwum_status.md`. Źródła prawdy: `PLAN.md`, `CONTRACTS.md`, ten plik.

## Stan bieżący (nadpisuj)

- **Data:** 2026-12-19. Merge `origin/main` (`f72ab8f`, gpu tests) w toku na lokalnym `main`; konflikt w `README.md` rozwiązany, commit merge jeszcze nie. Reszta tej sekcji pochodzi z `origin/main` i nie opisuje tygodnia 3.  
- **Data wpisu zdalnego:** 2026-12-12. **Tydzień:** 2 / 8, detekcja w toku (nie domknięta). **Kontrakty:** v0.4.
- **Branch:** `fix/stabilizacja` (od `main` `b254e66`, tag `tydzien-2-przed-naprawa`). Merge do `main` nie był robiony.  
- **Środowisko tej weryfikacji:** Python 3.13, nowy venv w `%TEMP%\anon-fresh-verify`, `pip install -e ".[dev,vision,audio,cpu]"` (kod 0), `pip check`: No broken requirements found. Profil `dev`, FFmpeg na PATH. W `.venv` repozytorium bywają naraz `onnxruntime` i `onnxruntime-gpu` — czysty venv ma tylko extra `cpu`.  
- **Weryfikacja od zera (ten venv, przed tą sesją):** `pytest` **636 zaliczonych, 0 nieudanych, 3 pominięte** (uprawnienia 0600 na Windows; `ANON_AUDIO_TEST_PL` i `_EN` nieustawione). `ruff check .` czysty. `mypy src`: 0 błędów w 40 plikach. `ruff format --check .` był wtedy niezaliczony (15 plików).  
- **Ta sesja (`.venv` repo, profil `dev`):** `ruff check .` i `ruff format --check .` czyste. `mypy src`: 0 błędów w 40 plikach. `node --test` GUI 14/14. Przed markerem pełny pytest: **636 zaliczonych, 3 pominięte, 325,35 s**. Po markerze `slow` domyślne `pytest`: **178 zaliczonych, 462 odznaczone, 14,40 s**. `pytest -m slow` (przed dopisaniem klipów pipeline/wideo): 407 zaliczonych, 3 pominięte, 312,87 s. Zebrane razem **640** testów (wcześniej 639; doszedł jeden test, żaden nie zniknął).  
- **Dym API** (`scripts/smoke_api.py`, kod 0): 16 PASS, 0 FAIL (konta, próbka 720p, login, upload, status `review`, detekcje, approve, restore 403/403/501, zły token 401, zły plik 422, nagłówki, CSV).  
- **Pipeline** na `data/samples/sample_720p.mp4` (1 s, testsrc, `ANON_AUDIO_MODEL_DIR=models`): `python -m src.core.pipeline` i `python -m core.pipeline` z `--scope face txt audio` kończą się kodem 0\. `warnings`: `plates_inactive, txt_inactive`.  
- **Ocena:** Security, audio (typy z `core`, prawdziwy Whisper base na CPU) i API/GUI są na kontrakcie v0.3. API nie uruchamia `run_pipeline` (atrapa czasu). Tablice to atrapa. Tekst w kadrze niezaczął się. RTSP niezaczął się.  
- **GPU (2026-12-14, RTX 3060 Ti 8 GB, profil `gpu`, osobny `.venv` z extra `gpu`):** `nvidia-smi` OK, ORT: Tensorrt/CUDA/CPU, `ctranslate2.get_cuda_device_count()` = 1, ale same te sprawdzenia nie wystarczyły: bez bibliotek CUDA 13 (ORT) i 12 (ctranslate2) ORT po cichu szedł na CPU, a Whisper padał przy pierwszej transkrypcji. Po dołożeniu kół `nvidia-*` z pip (README, „Procedura dla GPU”) oba działają. NVENC sprawdzony (`h264_nvenc`, `hevc_nvenc`: lista koderów + próba jednej klatki, kod 0). `bench_gpu.py` wykonany na 1080p i 4K (tabela „Pomiary”). YuNet + Whisper small mieszczą się razem w 8 GB (szczyt 2,4 GB na karcie). Tablice: brak wag, n/d.
- **Fraza do raportu (GPU):** Na RTX 3060 Ti YuNet daje 17,7 kl./s w 1080p i 7,7 kl./s w 4K (z kafelkowaniem), NVENC działa (4K: 58,6 kl./s wobec 40,5 kl./s libx264), a YuNet i Whisper small mieszczą się razem w 8 GB z dużym zapasem (szczyt 2,4 GB); tablice niezmierzone (brak wag).
- **Fraza do raportu:** Domyślne pytest pomija Whisper, scrypt i składanie klipów (14 s, 178 testów); pełny zestaw dalej jest. `recover_original` zniknęło z publicznego API security. Tablice, tekst, GPU i WER na prawdziwej mowie są niesprawdzone.
- **Fraza do raportu (merge):** Konflikt README przy scalaniu `origin/main` rozwiązany: zostaje opis modeli tygodnia 3; procedura GPU z gałęzi zdalnej weszła. Merge czeka na commit.

## Status modułów

| Moduł | Właściciel | Stan | Testy | Uwagi |
| :---- | :---- | :---- | :---- | :---- |
| core | A | działa na próbce | w 636 zaliczonych | `register_all` przy starcie CLI; atrapy dają `warnings` |
| vision | A | w toku | j.w. | YuNet na CPU; tablice `[]`; H.265, pion, syntetyczne 4K na CPU |
| stream | A | nie rozpoczęto | — |  |
| audio | B | działa na próbce | j.w.; 2 pominięte bez próbek env | Whisper base, CPU; `modify` to błąd do tyg. 5 |
| security | B | działa na próbce | w zestawie slow; 1 pominięty (0600) | sesje, `authorize_restore`, potem `load_mapping`; retencja otwarta |
| api \+ gui | C | w toku | `tests/api` w 636; `node --test` GUI 14/14 (wcześniej, nie w pytest) | API na atrabie postępu; WCAG czytnikiem niesprawdzone |

## Wymagania: stan realizacji

| ID | Skrót | Stan | Dowód |
| :---- | :---- | :---- | :---- |
| FR-01 | Walidacja plików | w toku | `tests/test_validation.py`, `tests/test_pipeline.py` |
| FR-02 | RTSP ≤ 15 s | nie rozpoczęto |  |
| FR-03 | Twarze 97% | w toku, niezmierzony cel | YuNet na syntetyku; brak prawdziwych twarzy w zbiorze |
| FR-04 | Tablice 95% | zablokowane | atrapa, brak wag |
| FR-05 | Tekst 95% | nie rozpoczęto | `txt_inactive` |
| FR-06 | Śledzenie | nie rozpoczęto | tyg. 5 |
| FR-07 | WER ≤ 10% | niezmierzony na prawdziwej mowie | TTS: WER 37,7% PL / 20,6% EN (nie reprezentatywne) |
| FR-08 | Zmiana głosu | odłożone | `modify` → `voice_mode_unavailable`; implementacja tyg. 5 |
| FR-09 | Wyjątek reportera | nie rozpoczęto |  |
| FR-10 | Odzyskanie oryginału | częściowo | `authorize_restore`, potem `load_mapping` (`decrypt_blob`); `core.restore_original` nie istnieje (API 501\) |
| FR-11 | Zakres Face/TXT/Audio | w toku | CLI `--scope`; sam `audio` nie woła wideo (test) |
| FR-12 | Podgląd i publikacja | w toku | API approve/reject na atrabie; GUI wg v0.3 |
| FR-13 | Retencja 5–30 dni | nie rozpoczęto | pole w konfiguracji jest; kasowania plików nie ma |
| FR-14 | CSV | w toku | `GET /reports/global?format=csv` (testy i dym) |
| NFR | WCAG, AES, 2FA, wydajność | częściowo | AES-GCM i TOTP w testach; audyt WCAG otwarty; GPU niezmierzone |

## Otwarte problemy

- \[PROBLEM\] 2026-12-19 · docs · „Stan bieżący” pochodzi z `origin/main` (2026-12-12/14) i nie opisuje prac tygodnia 3 na lokalnym `main` · otwarty  
- \[PROBLEM\] 2026-12-12 · gui · WCAG: brak czytnika, axe i wizualnego fokusu; 1.1.1, 1.4.3, 2.1.1 (poza zakładkami), 2.4.1, 2.4.7 odznaczone w `docs/wcag_checklist.md` · otwarty
- \[PROBLEM\] 2026-12-11 · security · kasowanie mapowań pod retencję FR-13 · otwarty  
- \[PROBLEM\] 2026-12-12 · audio · FR-07 i luki recall (liczby słowne, mówiony e-mail) zmierzone tylko na TTS · logiki nie zmieniano · otwarty  
- \[PROBLEM\] 2026-12-12 · audio · metryka `eval_audio_pii.py` (próg 0,85, własne słowa kluczowe) jest wstępna · otwarty  
- \[PROBLEM\] 2026-12-11 · vision · recall twarzy niezmierzony (brak prawdziwych nagrań); maska zakrywa tylko to, co detektor zwróci, więc tablice dziś nie są anonimizowane (`plates_inactive`) · otwarty  
- \[PROBLEM\] 2026-12-14 · vision · etykieta `nvenc=unverified_on_gpu` w logu `choose_encoder` (`src/vision/video.py` ok. l. 375, test `tests/vision/test_video_formats.py` ok. l. 247) jest stała i po sprawdzeniu NVENC na RTX nieaktualna · kodu pipeline nie ruszano · do decyzji A · otwarty  
- \[PROBLEM\] 2026-12-14 · scripts · `download_models.py --profile gpu`: skrót SHA-256 YuNet się nie zgadza (jest 0b6ceccb…), bo `raw.githubusercontent.com` zwraca wskaźnik Git LFS (131 B), nie model · ten sam commit przez `media.githubusercontent.com` daje 232 589 B i skrót zgodny z `docs/decyzje.md` · obejście w README, skryptu nie zmieniano · otwarty  
- \[PROBLEM\] 2026-12-14 · środowisko (maszyna z RTX) · `SSLKEYLOGFILE` wskazuje na potok AVG (`\\.\avgMonFltProxy\…`): HTTPS z Pythona daje `PermissionError` · pomaga `Remove-Item Env:SSLKEYLOGFILE` w sesji · otwarty (konfiguracja maszyny)  
- \[PROBLEM\] 2026-12-14 · pomiar · FPS i VRAM tablic (YOLOX-s) niezmierzone: brak wag, detektor to atrapa · po treningu `bench_gpu.py --plate-model` · otwarty  
- \[PROBLEM\] 2026-12-14 · pomiar · próbki GPU syntetyczne (`testsrc2`, bez twarzy), karta współdzielona z pulpitem (ok. 0,9 GB VRAM na starcie), więc FPS to koszt modelu, nie skuteczność; NVDEC wolniejszy od dekodowania CPU (hipoteza: kopia klatek do RAM, niezweryfikowana) · powtórzyć na prawdziwym materiale w tyg. 6–7 · otwarty  
- \[PROBLEM\] 2026-12-14 · audio/repo · VAD Silero (`faster_whisper.vad`) na GPU niesprawdzony; w `.venv` z RTX jest tylko `onnxruntime-gpu` 1.32.0 · otwarty  

Zamknięte 2026-12-14: \[PROBLEM\] 2026-12-11 gpu „pomiar RTX 3060 Ti odroczony” — **rozwiązany**. Dowód: `scripts/bench_gpu.py --profile gpu --samples 1080p 4k` wykonany na RTX 3060 Ti (`reports/bench_gpu.json`, tabela „Pomiary”); detekcja potwierdzona na `CUDAExecutionProvider` (po poprawce skrypt zgłasza fallback na CPU); NVDEC/NVENC zmierzone; scenariusze VRAM z Whisper small: „mieści się”. Bez tablic (osobny [PROBLEM]). Zamknięte też: \[PROBLEM\] 2026-12-12 vision „NVENC niesprawdzony na RTX” (próba jednej klatki `h264_nvenc` i `hevc_nvenc` kodem 0; transkodowanie NVENC zmierzone); zostaje tylko stała etykieta w logu (wyżej).  
- \[PROBLEM\] 2026-12-11 · vision · `extract_original_patches` (tyg. 3\) nie istnieje · otwarty  
- \[PROBLEM\] 2026-12-12 · api · `POST /jobs` nie woła `run_pipeline`; postęp z czasu, detekcje tylko ręczne · otwarty (integracja z A)

## Odstępstwa nadal aktualne

- \[ODSTĘPSTWO\] 2026-12-11 · tablice: plan tyg. 2 zakłada detektor → jest atrapa do treningu na GPU · PLAN bez zmian  
- \[ODSTĘPSTWO\] 2026-12-11 · security eksportuje też `configure`, `reset`, `read_audit`, `verify_audit_chain` (poza listą v0.3) · potrzebne modułowi · kontrakt bez dopisania  
- \[ODSTĘPSTWO\] 2026-12-12 · bitrate MP3 po wyciszeniu nie jest zachowany (`mux` bez `-b:a`) · `core.media` bez zmiany  
- \[ODSTĘPSTWO\] 2026-12-11 · id audio `det_aNNNN` · uzgodnić z A/C; kontrakt nie narzuca wzorca  
- \[ODSTĘPSTWO\] 2026-12-12 · API: postęp to atrapa czasu, `warnings` z `pipeline_warnings`, bez prawdziwych detekcji · integracja z A  
- \[ODSTĘPSTWO\] 2026-12-12 · `/` i `/static/*` są publiczne (ekran logowania); `Cache-Control: no-store` jest na całym API, nie tylko `/auth`  
- \[ODSTĘPSTWO\] 2026-12-12 · API: podgląd (`/preview/{token}`) i render (`POST /jobs/{id}/render`) to atrapa: plik podglądu \= próbka z `data/samples` lub `output_path`, render \= zmiana stanu z opóźnieniem 3 s (`RENDER_MOCK_SECONDS`), bez `run_pipeline` · integracja z A  
- \[ODSTĘPSTWO\] 2026-12-12 · GUI kończy polling także na `review` (zadanie czeka na redaktora)  
- \[ODSTĘPSTWO\] 2026-12-11 · wykrycia wideo scalane w odcinki bez śledzenia (tyg. 5\)  
- \[ODSTĘPSTWO\] 2026-12-12 · `create_user.py` pyta o rolę tylko bez `--login` (z flagą domyślnie `editor`)

Rozwiązane odstępstwa tygodnia 1 i zamknięte problemy są w `docs/archiwum_status.md`.

## Zmiany kontraktów

| Wersja | Data | Zmiana | Kogo dotyczy |
| :---- | :---- | :---- | :---- |
| v0.1 | — | wersja początkowa | wszyscy |
| v0.2 | — | `authorize_restore`, `/streams`, 2FA przy restore | wszyscy |
| v0.3 | 2026-12-12 | sesje, `create_user(..., role="editor")`, błędy API, upload, `warnings`, `modify` do tyg. 5 | A, B, C |
| v0.3 doprecyzowanie | 2026-12-12 | `max_upload_bytes`, `reporter_photos_dir` w profilu | A, C |
| v0.4 | 2026-12-12 | `core.restore_original(session, job_id, totp_code)` sam woła `authorize_restore`; `POST /jobs/{id}/preview-link` \+ `GET /preview/{token}` (HMAC, 5 min, Range, 403/410/409, CSP `media-src`, maskowanie w logach, wylogowanie unieważnia); `POST /jobs/{id}/render` (202; maskuje auto/approved/manual, nie rejected); `preview_stale` w `GET /jobs/{id}`; uwaga: bbox wideo \= suma ramek odcinka do tyg. 5 | A (restore\_original, render), C (GUI) |

## Decyzje techniczne

Skrót. Pełne licencje: `docs/decyzje.md`.

| Data | Decyzja | Licencja |
| :---- | :---- | :---- |
| 2026-12-01 | PyYAML, dataclass zamiast pydantic; FFmpeg przez subprocess | MIT; FFmpeg poza pip |
| 2026-12-01 | 720p–4K: krótszy bok 720–2160, dłuższy ≤ 3840 | — |
| 2026-12-11 | YuNet 2023mar; tablice: YOLOX-s do trenowania (nie Ultralytics/AGPL) | MIT / Apache-2.0; wagi COCO niepotwierdzone; zbiór WIDER FACE CC-BY-NC-ND |
| 2026-12-11 | OpenCV headless, numpy, onnxruntime (extra `cpu` albo `gpu`, nie oba) | Apache-2.0 / MIT |
| 2026-12-12 | cryptography, pyotp, scrypt; FastAPI, Pydantic, Uvicorn, httpx w testach | Apache-2.0 / BSD / MIT |
| 2026-12-12 | faster-whisper 1.2.1 \+ CTranslate2; WAV przez `wave`, MP3 przez FFmpeg | MIT; PyAV tranzytywnie, zaakceptowane (projekt akademicki) |

## Pomiary

Wiersze z 2026-12-11/12: profil `dev`, CPU. Wiersze z 2026-12-14: profil `gpu`, RTX 3060 Ti, próbki syntetyczne (`testsrc2`, 3 s, 30 kl./s, bez twarzy), `scripts/bench_gpu.py`. Skuteczność twarzy i tablic: brak.

| Data | Próbka | Metryka | Wynik |
| :---- | :---- | :---- | :---- |
| 2026-12-11 | szum 720p | YuNet | ok. 23 ms/klatkę |
| 2026-12-11 | testsrc2 720p, 2 s | dekodowanie / libx264 | 354 / 160 kl./s |
| 2026-12-11 | 10 klatek 720p | YuNet | 28,7 kl./s (bez twarzy) |
| 2026-12-12 | syntetyczne 4K, 12 kl. | YuNet z kafelkami | 596 ms/kl.; `mask_video` 135 ms/kl. |
| 2026-12-12 | VAD Silero, 4 s | czas | 0,03 s; mowa i cisza rozróżnione |
| 2026-12-12 | TTS `speech_pl.wav` 27,8 s | WER / recall wypowiedzi / recall danych | 37,7% / 80% / 60% — nie dla FR-07 |
| 2026-12-12 | TTS `speech_en.wav` 26,7 s | j.w. | 20,6% / 100% / 80% — nie dla FR-07 |
| 2026-12-12 | te same WAV, Whisper base int8 | RTF | PL 0,19–0,22; EN 0,12–0,20 |
| 2026-12-14 | gpu, 1080p | dekodowanie CPU / NVDEC | 285,2 / 152,7 kl./s (NVDEC wolniejszy) |
| 2026-12-14 | gpu, 1080p | transkodowanie libx264 veryfast / NVENC `h264_nvenc` p4 | 123,4 / 108,1 kl./s (obraz łatwy dla libx264) |
| 2026-12-14 | gpu, 1080p | YuNet (CUDAExecutionProvider, 20 kl.) | 17,7 kl./s (56,6 ms/kl.) |
| 2026-12-14 | gpu, 1080p | VRAM YuNet (ładowanie + inferencja, ponad start) | 170,9 MB (1284 MB łącznie na karcie) |
| 2026-12-14 | gpu, 4K | dekodowanie CPU / NVDEC | 180,1 / 90,6 kl./s |
| 2026-12-14 | gpu, 4K | transkodowanie libx264 veryfast / NVENC | 40,5 / 58,6 kl./s (NVENC 1,45×) |
| 2026-12-14 | gpu, 4K | YuNet z kafelkami (CUDA, 20 kl.) | 7,7 kl./s (129,1 ms/kl.) |
| 2026-12-14 | gpu, 4K | VRAM YuNet osobno (proces) / Whisper small float16 osobno | 170,9 MB (szczyt 1342 MB) / 1030,9 MB (szczyt 2194 MB); mieszczą się |
| 2026-12-14 | gpu, 4K | VRAM YuNet + Whisper small: sekwencyjnie (jeden proces) / naraz (dwa procesy) | 1035,4 MB (szczyt 2199 MB) / 1201,7 MB (szczyt 2366 MB); mieszczą się, zapas ok. 5,8 GB z 8192 MB |
| 2026-12-14 | gpu, 1080p / 4K | tablice YOLOX-s: FPS i VRAM | n/d (brak wag, atrapa) |
| 2026-12-14 | gpu (odrzucone) | pierwszy przebieg, ORT po cichu na CPU | YuNet 11,2 kl./s (1080p), 5,6 kl./s (4K): to wartości CPU, nie GPU |

Uwagi: VRAM YuNet w 4K w przebiegu głównym (50 MB) jest niewiarygodny jako koszt modelu (hipoteza: pamięć zachowana po poprzednim pomiarze); miarodajny jest wiersz „osobno”. Nie dopisano [PROBLEM] o pamięci: sekwencyjne uruchamianie (AGENTS.md) zostaje jako zapas przy YOLOX-s i OCR.

## Następne kroki

0. Dokończyć merge (`git commit`) po akceptacji rozwiązania konfliktu w `README.md`; potem zaktualizować „Stan bieżący” względem drzewa tygodnia 3.

1. A: prawdziwe nagrania twarzy i pomiar YuNet; trening tablic na GPU, potem `bench_gpu.py --plate-model`; decyzja o etykiecie `nvenc=unverified_on_gpu` i o adresie LFS w `download_models.py`; NVENC w pełnym potoku (`mask_video`, `hevc_nvenc`, H.265 4K) i VAD na GPU; powtórzyć pomiary na prawdziwym materiale i wolnej karcie.  
2. B: prawdziwa mowa pl/en zamiast TTS, zanim oceniać FR-07; (PyAV/GPL zaakceptowane, projekt akademicki).  
3. C: podłączyć `run_pipeline` pod `POST /jobs`; audyt WCAG; retencja plików (z A/B).  
4. A: `core.restore_original(session, job_id, totp_code)` (A3.3) z wywołaniem `authorize_restore` w środku; API przełączy się samo (jest już gotowe i przetestowane na atrapie).  
5. C: GUI przeciwko atrapie v0.4 (`preview-link`, `<video src>`, przycisk render, `preview_stale`).

## Dziennik (najnowsze na górze)

### 2026-12-19 · merge `origin/main` (`gpu tests`) do lokalnego `main`

- Konflikt tylko w `README.md` (akapit o pobieraniu modeli). Zostawiono opis z lokalnego `main`: YuNet + detektor tekstu + tablice YOLOv9 + Whisper, `ANON_AUDIO_MODEL_DIR` opcjonalna, akapity FR-04 i FR-05. Z `origin/main` weszły: procedura GPU (CUDA DLL), poprawka `bench_gpu.py` (faktyczny provider ORT), NVENC sprawdzony w `docs/decyzje.md`, `STATUS.md` w repo (wcześniej w `.gitignore` na lokalnym `main`).
- Pominięto z gałęzi zdalnej: obowiązkowe `$env:ANON_AUDIO_MODEL_DIR = "models"` oraz ręczne obejście LFS — `download_models.py` już bierze YuNet z `media.githubusercontent.com`, a audio bez zmiennej używa `models/`.
- Pliki: `README.md`. Testów w tej sesji nie uruchamiano (sama dokumentacja merge).
- \[PROBLEM\] 2026-12-19 · docs · „Stan bieżący” w tym pliku pochodzi z `origin/main` (2026-12-12/14) i nie opisuje prac tygodnia 3 na lokalnym `main` · otwarty

### 2026-12-14 · pomiary GPU (RTX 3060 Ti)

- Zmienione: `scripts/bench_gpu.py` (uwaga w wierszu, gdy sesja ORT nie jest na `CUDAExecutionProvider`, bo ORT po cichu wracał na CPU, a raport pisał „cuda”; VRAM detektora obejmuje ładowanie modelu, wcześniej 20 MB i 0 MB), `README.md` (procedura GPU, uwaga o LFS i `SSLKEYLOGFILE`), `docs/decyzje.md` (NVENC sprawdzony), `STATUS.md`.  
- Środowisko: koła `nvidia-*` z pip (CUDA 13 dla ORT, CUDA 12 dla `ctranslate2`), `nvidia-ml-py`; modele w `models/` (YuNet ręcznie z `media.githubusercontent.com`, skrót zgodny; Whisper small przez `download_models.py`); FFmpeg 9.1 z WinGet był poza `PATH` w nowej powłoce.  
- Próbki: `make_samples.py` robi tylko 720p/1080p do `data/samples` (bez 4K), więc `bench_gpu.py` generuje własne syntetyczne 1080p i 4K w katalogu tymczasowym. Skrypt uruchomiony 2 razy, wynik w `reports/bench_gpu.json`.  
- Testy: `ruff check scripts/bench_gpu.py` czysty. Testów jednostkowych nie uruchamiano (skrypt pomiarowy nie ma testów); wyniki i zamknięte [PROBLEM] wyżej.  

### 2026-12-12 · Kontrakt v0.4: podgląd, render, restore\_original

- Zmienione: `CONTRACTS.md` (v0.4, sekcja 10), `src/api/{main,store,schemas,middleware}.py`, nowy `src/api/previews.py`, `tests/api/{conftest,test_restore,test_state_machine,test_web}.py`, nowy `tests/api/test_preview_render.py`, `STATUS.md`.  
- Atrapa: token HMAC (klucz losowy na proces, po restarcie serwera stare linki dają 403), Range 206/416, 403 (zły token), 410 (wygasły lub po wylogowaniu), 409 (status), render 3 s, `preview_stale`, filtr logu `uvicorn.access`, CSP `media-src 'self'`.  
- Restore: API woła wyłącznie `core.restore_original(session, job_id, totp_code)`, gdy istnieje; bez niej `authorize_restore` \+ 501\.  
- Testy (profil `dev`): `pytest tests/api -m ""` **275 zaliczonych, 0 nieudanych** (190,87 s; testy API są oznaczone jako slow); `ruff check .` i `ruff format --check .` czyste; `mypy src` 0 błędów w 41 plikach. Pełnego pytest poza `tests/api` w tej sesji nie uruchamiano.  
- \[ODSTĘPSTWO\] o podwójnym `authorize_restore` zamknięte. Dowód: `tests/api/test_restore.py::test_api_calls_only_core_restore_when_it_exists` (zaliczony; `authorize_restore` podmienione na wyjątek) oraz `test_core_restore_denial_maps_to_403`.  
- Nie sprawdzono: GUI przeciw atrapie, odtwarzanie w prawdziwej przeglądarce, maskowanie logu na żywym uvicornie (testowany sam filtr).

### 2026-12-12 · Licencje: kontekst akademicki (tylko dokumentacja)

- Zmienione: `docs/decyzje.md` (sekcje: Kontekst licencyjny, PyAV, wagi YuNet/COCO), `AGENTS.md` (reguła licencji), nowy `THIRD_PARTY_LICENSES.md`, `STATUS.md`.  
- \[PROBLEM\] PyAV (GPL w kole) i \[PROBLEM\] licencje wag YuNet/COCO: zamknięte jako „zaakceptowane (projekt akademicki)"; zostaje notatka w `decyzje.md`. Bez zmian w kodzie, testów nie uruchamiano.

### 2026-12-12 · format, marker slow, bramka, usunięcie recover\_original

- `ruff format` (bez zmiany zachowania), potem `ruff check .` i `ruff format --check .` czyste. Domyślne pytest: 178 zaliczonych w 14,40 s (przed markerem pełny zestaw 325,35 s, 636/3). Zebrane 640 testów.  
- `scripts/check.ps1` bez `-Full`: kod 0\. W tym przebiegu pytest 178 zaliczonych w 12,42 s, ruff czysty, mypy 0, GUI 14/14. `-Full` dokłada pełny pytest i `scripts/smoke_api.py` (tego trybu nie odpalano w całości).  
- \[PROBLEM\] `recover_original` bez ponownego 2FA · rozwiązany. Funkcja usunięta z `security` (`__init__`, `store`, README). Poza testami nikt jej nie wołał. Dowód: `test_recover_original_absent_outside_tests` (w zestawie slow, zaliczony w 407). Odzyskanie: `authorize_restore`, potem `load_mapping` / `decrypt_blob`.  
- Nie sprawdzono w tej sesji: `check.ps1 -Full` od zera (pełny pytest i dym były mierzone osobno: slow 312,87 s przed dodatkowymi markerami mediów; dym API nie był powtarzany).

### 2026-12-12 · weryfikacja od zera i skrócenie STATUS

- Czysty venv: pytest 636/0/3, ruff check czysty, mypy 0, format check 15 plików. Dym API 16/16. Pipeline: `plates_inactive, txt_inactive`.  
- Nowe: `scripts/smoke_api.py`, `docs/archiwum_status.md`. Ten plik skrócony.  
- Nie sprawdzono: GPU, NVENC, prawdziwe twarze i tablice, WER na dłuższej mowie niż TTS, `core.restore_original` (nadal 501).

### 2026-12-12 · audio: modele, TTS, pomiar ASR

- `download_models.py`, `make_speech_samples.py`, `eval_audio_pii.py`. Whisper base na CPU. WER i recall z TTS nie są FR-07. Szczegóły i liczby: sekcja Pomiary i archiwum.

### 2026-12-12 · GUI wg v0.3

- Bearer w pamięci, bez `innerHTML`, MP4/MOV/MP3, ostrzeżenia, restore z nowym kodem. `node --test` 14/14. Czytnik i axe niesprawdzone.

### 2026-12-12 · API: upload, stany, detekcje, raporty

- Upload z limitem i `validate_media`, `job_`\+12 hex, approve tylko z `review`, CSV. Przetwarzanie zostaje atrapą czasu. Szczegóły w archiwum.