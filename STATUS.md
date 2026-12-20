# STATUS.md – dziennik projektu anonimizacji audio-wideo

> Skrót stanu. Pełny dziennik do 2026-12-12: `docs/archiwum_status.md`. Źródła prawdy: `PLAN.md`, `CONTRACTS.md`, ten plik.

## Stan bieżący (nadpisuj)

- **Data:** 2026-12-12. **Tydzień:** 2 / 8, detekcja w toku (nie domknięta). **Kontrakty:** v0.4.  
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

1. A: prawdziwe nagrania twarzy i pomiar YuNet; trening tablic na GPU, potem `bench_gpu.py --plate-model`; decyzja o etykiecie `nvenc=unverified_on_gpu` i o adresie LFS w `download_models.py`; NVENC w pełnym potoku (`mask_video`, `hevc_nvenc`, H.265 4K) i VAD na GPU; powtórzyć pomiary na prawdziwym materiale i wolnej karcie.  
2. B: prawdziwa mowa pl/en zamiast TTS, zanim oceniać FR-07; (PyAV/GPL zaakceptowane, projekt akademicki).  
3. C: podłączyć `run_pipeline` pod `POST /jobs`; audyt WCAG; retencja plików (z A/B).  
4. A: `core.restore_original(session, job_id, totp_code)` (A3.3) z wywołaniem `authorize_restore` w środku; API przełączy się samo (jest już gotowe i przetestowane na atrapie).  
5. C: GUI przeciwko atrapie v0.4 (`preview-link`, `<video src>`, przycisk render, `preview_stale`).

## Dziennik (najnowsze na górze)

### 2026-12-16 · środowisko wirtualne

- Zmienione: utworzone `.venv` w głównym katalogu repo, `STATUS.md`.
- Środowisko: Python 3.11.9 (Python 3.11.9-amd64), pip zaktualizowany, zależności z `requirements.txt`; `pip check`: No broken requirements found.
- Testy: instalacja i weryfikacja środowiska przeszły; suite testów nie był uruchamiany w tej sesji.
- Następny krok: uruchomić projekt przez `.venv\Scripts\python.exe` lub aktywować `.venv\Scripts\Activate.ps1`.