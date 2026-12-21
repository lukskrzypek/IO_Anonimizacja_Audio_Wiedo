# STATUS.md – dziennik projektu anonimizacji audio-wideo

> Skrót stanu. Dziennik tygodnia 4 poza trzema wpisami sprzed zamknięcia oraz dziennik wcześniejszy: `docs/archiwum_status.md`. Źródła prawdy: `PLAN.md`, `CONTRACTS.md`, ten plik.

## Stan bieżący (nadpisuj)

- **Data:** 2026-12-21. **Tydzień:** 5. **Kontrakty:** v0.7 (`CONTRACTS.md`). **Branch:** `a/tydzien-5` od tagu `tydzien-4` (`4eb4dfd`). Profil `dev`, Windows, `.venv` repo, Python 3.13.2.
- **Demo:** przeprowadzone. Tag `tydzien-4` i merge `a/tydzien-4` do `main` są na `4eb4dfd`. Gałąź `a/tydzien-5` wypchnięta.
- **Zakres bety na plikach:** logowanie 2FA, kolejka i worker w tle, detekcja twarzy/tablic/tekstu/mowy, korekta, render, podgląd, publikacja i raport. GUI po zalogowaniu woła `GET /jobs`, pokazuje `message_pl`, odtwarza wynik przez `preview-link` i ma „Zastosuj zmiany”. Poprawka podglądu: `e3cc8d3` (`media-src` z `blob:`).
- **Nagrania prowadzącego:** `video1.mp4` i `video2.mp4` przechodzą `validate_media`. Pipeline `face,txt,audio`, język `en`, profil `dev`: video1 1709 s, video2 4621 s. Zadania zapasowe z nocy 2026-12-20: `precompute_demo.py` zakończony, oba doszły do `review` (`data/demo-runtime/logs/precompute.log`). Opis bez danych osobowych: `docs/nagrania_prowadzacego.md`.
- **Ocena:** beta plików na kontrakcie v0.7. Skuteczność bez GT niezmierzona. RTSP niezaczął się. `security.delete_mappings` nie istnieje.
- **Przeniesione pozycje:** `PLAN_TYDZIEN5.md` sekcja 0 (audio/security od B, pytania do prowadzącego, pomiary RTX, skuteczność, A4.2c, siła maski, NVDA, nagranie ekranu, G2/G3).
- **Ryzyko:** `display_name` jest widoczne dla wszystkich zalogowanych; nazwy plików muszą być bez danych osobowych. Odrzucone detekcje zostawiają zaszyfrowane fragmenty w magazynie do retencji FR-13.
- **Fraza do raportu tygodniowego:** Zweryfikowano argumenty E0–E9 i poprawiono diagnostykę CUDA oraz brakujących danych przed sesją RTX.
- **GPU (2026-12-14, RTX 3060 Ti 8 GB, profil `gpu`):** pomiary w tabeli „Pomiary”. FPS/VRAM tablic na RTX nadal n/d.

## Status modułów

| Moduł | Właściciel | Stan | Testy | Uwagi |
| :---- | :---- | :---- | :---- | :---- |
| core | A | działa na próbce | w 343 zaliczonych (bramka domyślna) | kolejka, worker, `render_job`, `restore_original` |
| vision | A | działa na próbce | j.w. | YuNet, YOLOv9 tablic, tekst; skuteczność bez GT niezmierzona |
| stream | A | nie rozpoczęto | — | RTSP: tydzień 6 |
| audio | B | działa na próbce | j.w.; 2 pominięte bez próbek env | Whisper base, CPU; `modify` → tydzień 5 |
| security | B | działa na próbce | w zestawie slow; 1 pominięty (0600) | sesje, `authorize_restore`; brak `delete_mappings`; retencja otwarta |
| api + gui | C | działa na próbce | node 47/47; dym API 27/27 (ostatni `-Full`) | kontrakt v0.7; GUI z listą zadań, korektą i podglądem |

## Wymagania: stan realizacji

| ID | Skrót | Stan | Dowód |
| :---- | :---- | :---- | :---- |
| FR-01 | Walidacja plików | działa na próbce | `tests/test_validation.py`, `tests/test_pipeline.py`; video1/video2 przechodzą walidację |
| FR-02 | RTSP ≤ 15 s | nie rozpoczęto | tydzień 6 |
| FR-03 | Twarze 97% | w toku, niezmierzony cel | YuNet; brak GT; pętla skuteczności: `PLAN_TYDZIEN5.md` sekcja 0 pkt 6 |
| FR-04 | Tablice 95% | w toku, niezmierzony cel | wagi YOLOv9 obecne; skuteczność bez GT; `PLAN_TYDZIEN5.md` sekcja 0 pkt 6 |
| FR-05 | Tekst 95% | w toku, niezmierzony cel | detekcje tekstu na video1/video2; `PLAN_TYDZIEN5.md` sekcja 0 pkt 6 i 8 |
| FR-06 | Śledzenie | nie rozpoczęto | `PLAN_TYDZIEN5.md` sekcja 1 |
| FR-07 | WER ≤ 10% | niezmierzony na prawdziwej mowie | TTS: WER 37,7% PL / 20,6% EN; `PLAN_TYDZIEN5.md` sekcja 0 pkt 1 i 5 |
| FR-08 | Zmiana głosu | odłożone | `modify` → `voice_mode_unavailable`; `PLAN_TYDZIEN5.md` sekcja 1 |
| FR-09 | Wyjątek reportera | nie rozpoczęto | `PLAN_TYDZIEN5.md` sekcja 1 |
| FR-10 | Odzyskanie oryginału | działa na próbce | `core.restore_original`; E2E restore 200 po approve |
| FR-11 | Zakres Face/TXT/Audio | działa na próbce | CLI `--scope`; GUI wybór zakresu |
| FR-12 | Podgląd i publikacja | działa na próbce | E2E + GUI: lista zadań, korekta, render, podgląd, approve |
| FR-13 | Retencja 5–30 dni | nie rozpoczęto | pole w konfiguracji jest; kasowania plików nie ma; wymaga `delete_mappings` (`PLAN_TYDZIEN5.md` sekcja 0 pkt 2), potem sekcja 1 |
| FR-14 | CSV | w toku | `GET /reports/global?format=csv`; statystyki globalne: `PLAN_TYDZIEN5.md` sekcja 1 |
| NFR | WCAG, AES, 2FA, wydajność | częściowo | AES-GCM i TOTP w testach; NVDA i G2: `PLAN_TYDZIEN5.md` sekcja 0 pkt 9 i 12 |

## Otwarte problemy

- \[PROBLEM\] 2026-12-19 · beta/DoD pkt 5 · brak nagrania ekranu udanego przebiegu (plan awaryjny z `docs/demo.md` na nim stoi) · otwarty
- \[PROBLEM\] 2026-12-19 · próbki · `video1.mp4`: obraz ok. 41 s przy dźwięku ok. 129 s oraz błędy dekodowania H.264 (`Invalid NAL unit size`); `validate_media` przepuszcza plik, bo patrzy na długość kontenera · pipeline na oryginale zakończył się kodem 0 · obejście: ponowny eksport albo kopia ffmpeg obok pliku (komenda w `docs/nagrania_prowadzacego.md`, niesprawdzona) · otwarty
- \[PROBLEM\] 2026-12-19 · audio · na nagraniach prowadzącego `find_pii` dał 0 i 2 zakresy `name`, a w transkrypcie jest więcej imion i nazwisk (część bez wielkiej litery, same nazwiska) · hipoteza: reguły i krótka lista imion · otwarty
- \[PROBLEM\] 2026-12-19 · vision · arkusz kontrolny: część twarzy w tle bez maski, napisy w belkach często nadal czytelne; 4 i 18 detekcji tablic na materiale bez widocznych tablic · brak GT, skuteczność niezmierzona · otwarty
- \[PROBLEM\] 2026-12-20 · vision · priorytet: po becie · Maskowanie tekstu: (1) maskowany jest cały wykryty tekst, nie tylko dane osobowe (zgodne z A3.1 i wymaganiem „tekst widoczny w kadrze”; decyzja o selektywnym maskowaniu zależy od odpowiedzi prowadzącego); (2) duże napisy (np. paski stacji) pozostają czytelne po pikselizacji, bo rozmiar bloku nie rośnie z wysokością ramki; siła maski ma zależeć od wysokości (prompt A5.x w PLAN_TYDZIEN4.md), bez powiększania obszaru. Na demo bez zmian. · otwarty
- \[PROBLEM\] 2026-12-19 · security · brak `security.delete_mappings`: `PATCH` ze `status=rejected` zostawia zaszyfrowane fragmenty (`det_id`, `det_id.pNNNN`) w magazynie do retencji FR-13. Manifest po renderze ich nie wskazuje, więc `restore` ich nie używa. W kodzie `# TODO(delete_mappings)` w `src/api/main.py` · otwarty
- \[PROBLEM\] 2026-12-12 · gui · WCAG: brak czytnika i axe. Na `c/gui-t3-4` checklista odhacza m.in. 2.1.1 (zakładki, których już nie ma), 1.4.3 (skrypt kontrastu bierze kolory fallback, nie zmienne z `styles.css`) i 4.1.2 (`role=tab`). Fokus `#d97706` na tle strony `#f4f6f9` ma 2,94:1 (próg 3:1) · otwarty
- \[PROBLEM\] 2026-12-11 · security · kasowanie mapowań pod retencję FR-13 · otwarty  
- \[PROBLEM\] 2026-12-12 · audio · FR-07 i luki recall (liczby słowne, mówiony e-mail) zmierzone tylko na TTS · logiki nie zmieniano · otwarty  
- \[PROBLEM\] 2026-12-12 · audio · metryka `eval_audio_pii.py` (próg 0,85, własne słowa kluczowe) jest wstępna · otwarty  
- \[PROBLEM\] 2026-12-11 · vision · recall twarzy niezmierzony (brak GT na prawdziwych nagraniach); maska zakrywa tylko to, co detektor zwróci. Skuteczność tablic nadal niezmierzona · otwarty  
- \[PROBLEM\] 2026-12-14 · vision · etykieta `nvenc=unverified_on_gpu` w logu `choose_encoder` (`src/vision/video.py` ok. l. 375, test `tests/vision/test_video_formats.py` ok. l. 247) jest stała i po sprawdzeniu NVENC na RTX nieaktualna · kodu pipeline nie ruszano · do decyzji A · otwarty  
- \[PROBLEM\] 2026-12-14 · scripts · `download_models.py --profile gpu`: skrót SHA-256 YuNet się nie zgadza (jest 0b6ceccb…), bo `raw.githubusercontent.com` zwraca wskaźnik Git LFS (131 B), nie model · ten sam commit przez `media.githubusercontent.com` daje 232 589 B i skrót zgodny z `docs/decyzje.md` · obejście w README, skryptu nie zmieniano · otwarty  
- \[PROBLEM\] 2026-12-14 · środowisko (maszyna z RTX) · `SSLKEYLOGFILE` wskazuje na potok AVG (`\\.\avgMonFltProxy\…`): HTTPS z Pythona daje `PermissionError` · pomaga `Remove-Item Env:SSLKEYLOGFILE` w sesji · otwarty (konfiguracja maszyny)  
- \[PROBLEM\] 2026-12-14 · pomiar · FPS i VRAM tablic (YOLOX-s) niezmierzone: brak wag, detektor to atrapa · po treningu `bench_gpu.py --plate-model` · otwarty  
- \[PROBLEM\] 2026-12-14 · pomiar · próbki GPU syntetyczne (`testsrc2`, bez twarzy), karta współdzielona z pulpitem (ok. 0,9 GB VRAM na starcie), więc FPS to koszt modelu, nie skuteczność; NVDEC wolniejszy od dekodowania CPU (hipoteza: kopia klatek do RAM, niezweryfikowana) · powtórzyć na prawdziwym materiale w tyg. 6–7 · otwarty  
- \[PROBLEM\] 2026-12-14 · audio/repo · VAD Silero (`faster_whisper.vad`) na GPU niesprawdzony; w `.venv` z RTX jest tylko `onnxruntime-gpu` 1.32.0 · otwarty  
- \[PROBLEM\] 2026-12-11 · vision · `extract_original_patches` (tyg. 3\) nie istnieje · otwarty  

Zamknięte 2026-12-20: \[PROBLEM\] 2026-12-19 demo „zadania zapasowe video1/video2 nie są jeszcze policzone” — **rozwiązany**. Dowód: `data/demo-runtime/logs/precompute.log` (2026-12-20 02:40, oba zadania `review`) oraz `data/demo-runtime/demo_jobs.json`.

Zamknięte 2026-12-20: \[PROBLEM\] 2026-12-19 gui/demo „GUI po zalogowaniu nie wczytuje zadań / brak listy `GET /jobs`” — **rozwiązany**. Dowód: `node --test tests/gui/*.test.js` 47/47, w tym „Logowanie → Zadania: textContent dla <img onerror>, zmiana statusu i koniec odświeżania”; merge `6fd2081`.

Zamknięte 2026-12-20: \[PROBLEM\] 2026-12-20 gui „R-gui: brak `message_pl`, brak odświeżenia po renderze, mysz zawsze dodaje maskę `face`” — **rozwiązany**. Dowód: testy node „Błąd zadania preferuje niepuste message_pl”, „Otwórz: postęp → powód błędu z GET /jobs/{id}”, „Otwórz i render: ponowne pobranie wykryć, raportu i podglądu”, „Mysz i klawiatura: zgodne typy, domyślnie twarz”, „POST /detections przenosi typ z selektora dla obu sposobów dodania” (47/47).

Zamknięte 2026-12-20: \[PROBLEM\] 2026-12-19 beta/DoD pkt 1 „scenariusz z GUI nie przechodzi na video1 i video2” — **rozwiązany**. Dowód: zadania zapasowe w `review` (log precompute), GUI z listą i podglądem (node 47/47), demo przeprowadzone; poprawka odtwarzania `e3cc8d3`.

Zamknięte 2026-12-19: \[PROBLEM\] 2026-12-12 api „`POST /jobs` nie woła `run_pipeline`” — **rozwiązany**. Dowód: `tests/api/test_e2e_job.py::test_upload_correct_render_approve_restore` (upload → prawdziwy podproces → korekta → render → approve → restore 200), `python scripts/smoke_api.py` 25 PASS.

Zamknięte 2026-12-19: \[PROBLEM\] 2026-12-19 testy „restore w E2E daje 200 mimo atrapy `register_all`” — **rozwiązany**. Przyczyna: fixture brała `bootstrap.register_all` po autouse `_no_real_modules`, więc proces API nie miał `get_video_originals`. Dowód: `tests/api/test_e2e_job.py` rejestruje `vision.video.register` / `audio.pipeline.register` i asercja `get_video_originals() is not None`; test zaliczony.

Zamknięte 2026-12-14: \[PROBLEM\] 2026-12-11 gpu „pomiar RTX 3060 Ti odroczony” — **rozwiązany**. Dowód: `scripts/bench_gpu.py --profile gpu --samples 1080p 4k` wykonany na RTX 3060 Ti (`reports/bench_gpu.json`, tabela „Pomiary”); detekcja potwierdzona na `CUDAExecutionProvider` (po poprawce skrypt zgłasza fallback na CPU); NVDEC/NVENC zmierzone; scenariusze VRAM z Whisper small: „mieści się”. Bez tablic (osobny [PROBLEM]). Zamknięte też: \[PROBLEM\] 2026-12-12 vision „NVENC niesprawdzony na RTX” (próba jednej klatki `h264_nvenc` i `hevc_nvenc` kodem 0; transkodowanie NVENC zmierzone); zostaje tylko stała etykieta w logu (wyżej).  

## Odstępstwa nadal aktualne

- \[ODSTĘPSTWO\] 2026-12-11 · tablice: plan tyg. 2 zakłada detektor → jest atrapa do treningu na GPU · PLAN bez zmian  
- \[ODSTĘPSTWO\] 2026-12-11 · security eksportuje też `configure`, `reset`, `read_audit`, `verify_audit_chain` (poza listą v0.3) · potrzebne modułowi · kontrakt bez dopisania  
- \[ODSTĘPSTWO\] 2026-12-12 · bitrate MP3 po wyciszeniu nie jest zachowany (`mux` bez `-b:a`) · `core.media` bez zmiany  
- \[ODSTĘPSTWO\] 2026-12-11 · id audio `det_aNNNN` · uzgodnić z A/C; kontrakt nie narzuca wzorca  
- \[ODSTĘPSTWO\] 2026-12-19 · `warnings` w stanie `queued` są puste: ostrzeżenia o atrapach liczy worker po przetworzeniu (API nie ładuje modeli, więc nie zna ich stanu). Postęp to etapy pipeline (3/8/15/60/90/95 %), bez postępu wewnątrz etapu · do A4.1b  
- \[ODSTĘPSTWO\] 2026-12-12 · `/` i `/static/*` są publiczne (ekran logowania); `Cache-Control: no-store` jest na całym API, nie tylko `/auth`  
- \[ODSTĘPSTWO\] 2026-12-12 · GUI kończy polling także na `review` (zadanie czeka na redaktora)  
- \[ODSTĘPSTWO\] 2026-12-11 · wykrycia wideo scalane w odcinki bez śledzenia (tyg. 5\)  
- \[ODSTĘPSTWO\] 2026-12-12 · `create_user.py` pyta o rolę tylko bez `--login` (z flagą domyślnie `editor`)
- \[ODSTĘPSTWO\] 2026-12-21 · R-kit: wyniki sesji RTX miały trafiać do `docs/pomiary/` · są w `docs/pomiary/rtx_session/<data>/`, żeby nie mieszać z dotychczasowymi plikami · nakładka `rtx_session.ps1` pominięta, bo katalogi DLL NVIDIA ustawia Python (`measure_common.register_nvidia_dlls`)

Rozwiązane odstępstwa tygodnia 1 i zamknięte problemy są w `docs/archiwum_status.md`.

## Zmiany kontraktów

| Wersja | Data | Zmiana | Kogo dotyczy |
| :---- | :---- | :---- | :---- |
| v0.1 | — | wersja początkowa | wszyscy |
| v0.2 | — | `authorize_restore`, `/streams`, 2FA przy restore | wszyscy |
| v0.3 | 2026-12-12 | sesje, `create_user(..., role="editor")`, błędy API, upload, `warnings`, `modify` do tyg. 5 | A, B, C |
| v0.3 doprecyzowanie | 2026-12-12 | `max_upload_bytes`, `reporter_photos_dir` w profilu | A, C |
| v0.4.1 (propozycja, nie uzgodniona) | 2026-12-19 | `GET /jobs/{id}` ma opcjonalne `message_pl` (komunikat po polsku, tylko przy `status=error`; w pozostałych stanach pola nie ma). Bez tego GUI nie pokaże powodu błędu. `CONTRACTS.md` bez zmian do uzgodnienia | C (GUI), A |
| v0.4 | 2026-12-12 | `core.restore_original(session, job_id, totp_code)` sam woła `authorize_restore`; `POST /jobs/{id}/preview-link` \+ `GET /preview/{token}` (HMAC, 5 min, Range, 403/410/409, CSP `media-src`, maskowanie w logach, wylogowanie unieważnia); `POST /jobs/{id}/render` (202; maskuje auto/approved/manual, nie rejected); `preview_stale` w `GET /jobs/{id}`; uwaga: bbox wideo \= suma ramek odcinka do tyg. 5 | A (restore\_original, render), C (GUI) |
| v0.6 | 2026-12-19 | Maskery w `core.registry` (`register_video_masker` / `register_audio_masker`); `core.render_job` nakłada maski na oryginał i woła `save_originals`; `save_detection_mappings` dla maski ręcznej; approve kopiuje wynik do `published/<job_id>/`. Powód: render nie może importować wnętrzności `vision`/`audio`. | B (audio `register()`), C (API, worker) |
| v0.7 | 2026-12-20 | `GET /jobs` dla wszystkich zalogowanych (filtr i limit), 409 `preview_stale` / `render_in_progress` przy approve, atomowe decyzje w `state.json`. Powód: powrót do zadań po restarcie i ochrona przed publikacją starego wyniku. | A (core, worker), C (API, GUI); bez zmian interfejsu B |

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
| 2026-12-19 | video1.mp4, face+txt+audio, en, profil `dev` | pipeline CPU | 1709 s (13,3×); face 29, plate 4, text 76, speech_pii 0 |
| 2026-12-19 | video2.mp4, face+txt+audio, en, profil `dev` | pipeline CPU | 4621 s (33,3×); face 197, plate 18, text 362, speech_pii 2 |
| 2026-12-19 | klip 10 s z video2, zakres audio, en, profil `dev` | pipeline CLI | 3 s; wynik 2 781 873 B; warnings brak |
| 2026-12-20 | video1+video2, demo, profil `dev` | `precompute_demo.py` | oba zadania `review` (log 01:47–02:40) |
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

1. Najpierw `PLAN_TYDZIEN5.md` sekcja 0, pozycje 1–5: praca B (audio, security/`delete_mappings`), pytania do prowadzącego. Na RTX sprawdzić dostępność `scripts/download_fleurs.py`, powtórzyć `--dry-run`, wymusić E0 (`E0 --force`), potem `--quick` i E0–E8 (E9 gdy są wagi SCRFD).
2. Potem tydzień 5 na `a/tydzien-5` według `PLAN_TYDZIEN5.md` sekcja 1: śledzenie, wyjątek reportera, zmiana głosu, retencja, CSV, ekran restore.
3. Równolegle sekcja 0 pozycje 6–9 i 12: skuteczność, A4.2c, siła maski, NVDA, G2/G3. Nagranie ekranu: pozycja 10.

## Dziennik (najnowsze na górze)

### 2026-12-21 · eval_wer_fleurs: odczyt 32-bit IEEE float WAV z FLEURS (bez PyAV)

- **[PROBLEM]** Rozwiązany: pliki WAV w archiwum `test.tar.gz` FLEURS mają format 32-bit IEEE float (`fmt_tag = 3`), którego `wave` ze standardowej biblioteki nie obsługuje (`wave.Error: unknown format: 3`). Przez fallback na `str(wav)` kod trafiał na `av.open(..., metadata_errors="ignore")` w `av==19.1.0`.
- Naprawa: `_read_wav_16k()` w `scripts/eval_wer_fleurs.py` parsuje nagłówek RIFF/WAVE bezpośrednio przez `struct` + `numpy` (PCM int16/32 i IEEE float32/64) i zwraca tablicę `float32` 16 kHz oraz dokładny czas nagrania.
- Testy: dodano `test_read_wav_16k_supports_ieee_float32` (`tests/scripts/test_rtx_session_e5_e8.py`, 27/27 przeszły), Ruff i mypy czyste; dodatkowo potwierdzono na żywo na RTX (`eval_wer_fleurs.py --lang pl --model base --device cuda --limit 1`: `format=tsv+tar.gz`, `urzadzenie=cuda`, `rtf=0.070`, `vram_szczyt_mb=1568.0`).
- Pliki: `scripts/eval_wer_fleurs.py`, `tests/scripts/test_rtx_session_e5_e8.py`, `STATUS.md`.

### 2026-12-21 · measure_common: idempotentny `register_nvidia_dlls` (limit PATH 32767 na Windows)

- **[PROBLEM]** Rozwiązany: pełna sesja `rtx_session.py --force` wywaliła się przy `E7/modele` z `ValueError: the environment variable is longer than 32767 characters`, bo `register_nvidia_dlls()` w `scripts/measure_common.py` było wołane przy każdym kroku przez `child_env()` i za każdym razem doklejało te same katalogi `nvidia/*/bin` na początek `os.environ["PATH"]`.
- Naprawa: `register_nvidia_dlls()` deduplikuje wpisy w `PATH` (z `os.path.normcase`) i zapamiętuje katalogi dodane przez `os.add_dll_directory`. Dodano test `test_register_nvidia_dlls_is_idempotent` w `tests/scripts/test_measure_common.py`.
- Pliki: `scripts/measure_common.py`, `tests/scripts/test_measure_common.py`, `STATUS.md`.

### 2026-12-21 · Poprawki 5 błędów z przebiegu `--quick` na RTX

- **E1 (`scripts/bench_gpu.py`)**: `_actual_provider()` obsługuje teraz `PlateDetector` (`open-image-models`) oraz fallback na `measure_common.actual_profile_payload()["ort"]`, usuwając fałszywy alarm `sesja GPU zgłosiła CPU` dla YOLOv9.
- **E3/E8 (`src/audio/settings.py`, `scripts/measure_common.py`, `scripts/rtx_session.py`)**: `AudioSettings.from_env()` czyta `APP_PROFILE` (gdy brak `ANON_AUDIO_PROFILE`), dzięki czemu Whisper w pipeline profilu `gpu` uruchamia się na CUDA zamiast cichego `dev`/CPU. Pomocnicza sesja `silero_vad*.onnx` z `faster-whisper` pozostaje w polu `ort`, ale nie zmienia `urzadzenie` z `cuda` na `mieszane`.
- **E6 (`scripts/import_public_dataset.py`)**: importer TextOCR szuka wypakowanych obrazów również w `val_images/` (nie tylko `train_images/` i `train_val_images.zip`); przeimportowano `data/samples/public/converted/textocr/index.json`.
- **E7 (`scripts/eval_wer_fleurs.py`)**: wczytywanie 16 kHz mono WAV przez stdlib `wave` + `numpy` (przekazywanie tablicy do `model.transcribe`), co omija niekompatybilność `av==19.1.0` z `faster-whisper==1.2.1` (`av.open(..., metadata_errors="ignore")`).
- **E8 (`scripts/measure_common.py`, `scripts/bench_audio.py`)**: `loop_audio()` i `bench_audio.py` konwertują kontenery wideo (np. `.mp4`) do tymczasowego `.wav` (16 kHz mono) przed przekazaniem do `audio_io.open_as_wav`.
- Pliki: `scripts/bench_gpu.py`, `src/audio/settings.py`, `scripts/measure_common.py`, `scripts/rtx_session.py`, `scripts/import_public_dataset.py`, `scripts/eval_wer_fleurs.py`, `scripts/bench_audio.py`, `tests/scripts/test_measure_common.py`, `tests/scripts/test_rtx_session_e5_e8.py`, `STATUS.md`. Testy: `pytest tests/scripts tests/audio` zielone (0 błędów, 3 skipped), Ruff czysty, mypy czyste dla `src/audio/settings.py`, `scripts/measure_common.py`, `scripts/rtx_session.py`, `scripts/eval_wer_fleurs.py`.

### 2026-12-21 · FLEURS: obsługa 3 układów (tsv, data/tsv+tar.gz, parquet) w E0 i eval_wer_fleurs

- `scripts/eval_wer_fleurs.py`: dodano wykrywanie i obsługę wszystkich trzech układów FLEURS (`<dir>/<lang>/test.tsv`, `<dir>/data/<lang>/test.tsv` z `audio/test/*.wav` lub `audio/test.tar.gz` oraz `<dir>/parquet-data/<lang>/test-*.parquet`). Kolejność wyboru: `tsv+wav` / `tsv+tar.gz`, potem `parquet`; skrypt wypisuje wybrany format i zapisuje pole `format` w podsumowaniu JSON. Przy braku zbioru komunikat wymienia wszystkie sprawdzone ścieżki.
- `scripts/rtx_session.py`: `builtin_e0_assets` (`E0/zbiory`) akceptuje każdy z 3 układów FLEURS (wystarczy jeden dla `pl_pl` i `en_us`), a w komunikacie `Brak:` wymienia wszystkie 3 sprawdzone ścieżki.
- Testy: dodano `test_e0_assets_accepts_each_fleurs_layout` oraz `test_eval_wer_fleurs_layouts_and_priority` na katalogach tymczasowych (atrapa `pyarrow.parquet` i prawdziwe archiwum `.tar.gz`).
- Pliki: `scripts/eval_wer_fleurs.py`, `scripts/rtx_session.py`, `tests/scripts/test_rtx_session.py`, `tests/scripts/test_rtx_session_e5_e8.py`, `STATUS.md`. Profil `dev`: pytest RTX/doctor 86 przeszło, Ruff i mypy czyste.

### 2026-12-21 · RTX E7: przyczyna „--devicecuda” i wspólny builder argumentów

- **[PROBLEM]** Rozwiązany (przyczyna poza kodem): w `scripts/rtx_session.py` kroki `pl_medium` i `en_medium` nie miały osobnej ścieżki i budowały dwa oddzielne tokeny `["--device", "cuda"]`. W surowym wyjściu `--dry-run` spacja między `--device` a `cuda` jest obecna, ale dla `pl_medium` i `en_medium` przypada dokładnie na kolumnę 361 — przy zawijaniu długich linii w terminalu Windows/IDE końcowa spacja na granicy szerokości okna znika, przez co odczyt z terminala wygląda jak `--devicecuda` (ta sama przyczyna dotyczyła wcześniejszych pozornych sklejeń w E6/E8).
- Refaktoryzacja i zabezpieczenie: wydzielono wspólną funkcję `e7_eval_argv()` w `scripts/rtx_session.py` dla wszystkich kroków ewaluacji E7; rozszerzono `test_dry_run_all_arguments` i dodano `test_e7_all_steps_use_shared_argv_builder` w `tests/scripts/test_rtx_session.py`.
- Pliki: `scripts/rtx_session.py`, `tests/scripts/test_rtx_session.py`, `STATUS.md`. Profil `dev`: pytest RTX/doctor 82 przeszło, Ruff i mypy czyste.

### 2026-12-21 · RTX: argumenty i diagnostyka E0

- **[PROBLEM]** Zgłoszone sklejenia E6/E8: lokalnie polecenia były już listami, podgląd skracał ścieżki i nie cytował argumentów. Wyświetlanie przez `subprocess.list2cmdline`; `test_dry_run_all_arguments` przeszedł dla pełnego i szybkiego E0–E9. Do potwierdzenia na RTX.
- **[PROBLEM]** Rozwiązany w testach: ogólna porada ORT przy dowolnym błędzie, dziedziczenie profilu `dev` i ucięte braki zbiorów. E0 wymusza `gpu`, pokazuje oddzielne ścieżki i naprawy; tylko `cuda_sesje` przy braku dostawcy sugeruje ORT. Przeszły `test_missing_cuda_provider`, `test_preflight_cpu_session_fails`, `test_doctor_leaves_ort_repair_to_cuda_step`, `test_e0_assets_console`, `test_missing_cuda_environment_is_readable`.
- **[PROBLEM]** Otwarty: `scripts/download_fleurs.py` jest nieśledzony (`git status`), więc może go brakować na RTX. Pobierania danych i instalacji CUDA 12/13 z README nie uruchamiano.
- Pliki: `scripts/rtx_session.py`, `scripts/rtx_preflight.py`, `scripts/doctor.py`, `tests/scripts/test_rtx_session.py`, `tests/scripts/test_rtx_session_e9.py`, `README.md`, `STATUS.md`. Profil `dev`, atrapy: pytest RTX/doctor 81 przeszło, 47 poza zakresem; Ruff i mypy skryptów OK.

### 2026-12-21 · rtx_podsumowanie.py: raport z sesji RTX

- Nowy skrypt `scripts/rtx_podsumowanie.py` czyta `podsumowanie.json` etapów E1–E8 i rekordy kroków z `docs/pomiary/rtx_session/<data>/` oraz wylicza listę `docs/pomiary/*.json`; zapisuje `docs/pomiary/rtx_podsumowanie_<data>.md` (8 sekcji + anomalie). Opóźnienie RTSP: L + f·L + N (N z `--narzut-s`, domyślnie 0, bo narzutu wejścia/wyjścia RTSP nie mierzymy).
- [ODSTĘPSTWO] Opóźnienie RTSP jest oszacowaniem z RTF przetwarzania pliku (E3), nie pomiarem na strumieniu; opisane w raporcie. Pomiar na żywo należy do tygodnia 6–7.
- [PROBLEM] otwarty: raport sprawdzony tylko na przykładowych JSON (nazwy pól wzięte z hooków `rtx_session.py`); do potwierdzenia na prawdziwej sesji z RTX.
- Pliki: `scripts/rtx_podsumowanie.py`, `tests/scripts/test_rtx_podsumowanie.py`, `README.md`. Testy: `tests/scripts` zielone, ruff i mypy czyste dla nowych plików.
### 2026-12-21 · rtx_session: etap E9 (SCRFD-10G, opcjonalny)

- E9 woła `eksperyment_detektora.py bench` (YuNet kontra SCRFD-10G, warianty a/b/c). Domyślnie wyłączony (`Stage.opt_in`): uruchamia go tylko `--only E9` (lub `E9` pozycyjnie), `--dry-run` bez `--only` go nie pokazuje. Krok `wagi` wymaga `SCRFD_ONNX` poza repo, SHA-256 zgodnego z `docs/decyzje.md` oraz CUDA ORT i nvidia-smi; licencja i skrót zapisane w `E9/wagi.json`. `bench` ma `requires: wagi`, więc bez wag się nie uruchamia (status `pominiety`, powód w JSON i w konsoli). Podsumowanie: tabela kosztu i werdykt 1080p ≤ 100 ms, ostrzeżenie o licencji niekomercyjnej.
- [ODSTĘPSTWO] Usunięto domyślną ścieżkę `models/det_10g.onnx`: wagi (licencja non-commercial) mają leżeć poza repo, więc tylko zmienna `SCRFD_ONNX`.
- [PROBLEM] otwarty: E9 nie uruchomiony na RTX (brak GPU i wag na laptopie); tylko testy z atrapami. Zamknę po przebiegu na karcie.
- Pliki: `scripts/rtx_session.py`, `tests/scripts/test_rtx_session_e9.py`, `README.md`. Kod produktowy i `eksperyment_detektora.py` bez zmian.
- Testy: `tests/scripts` zielone (w tym 12 nowych E9), ruff czysty.
### 2026-12-21 · rtx_session: etapy E5–E8

- E5: `eksperyment_skala.py --bench-video` liczy teraz baseline i profil, mediana i p95 na klatkę, szczytowy VRAM (`PeakVram` w `measure_common`). E6: PP4AV/WIDER/TextOCR × kafelki off/profile, próg 0,05 w JSONL, protokół i progi offline, `E6/tabela.md`. E7: WER surowy i znormalizowany (normalizator `src/audio`), RTF, szczyt VRAM; `download_models.py --whisper-extra` obsługuje base/medium/large-v3. E8: video2, video1 (wyniki w katalogu tymczasowym), restore, audio 30 min, liczba i typy warnings.
- Naprawiono przy okazji: sweep w `eval_detections.py` dostał `--tag` (bez niego wyniki dev/test i off/profile nadpisywały się), log kroku rośnie na bieżąco, podsumowanie etapu zapisuje się po każdym kroku, `measure_video_samples.py --output-dir`, WER „znormalizowany” liczony normalizatorem z `src/audio` na surowej referencji (nie kolumną norm z TSV), VRAM w E7 jako szczyt, nie wartość końcowa.
- [ODSTĘPSTWO] PP4AV w E6 idzie jednym przebiegiem `--split all`, nie osobno dev i test: `choose_thresholds` wybiera próg na dev i stosuje na test, więc oba splity muszą być w jednym JSONL. Tabela i tak rozdziela dev/test.
- [ODSTĘPSTWO] `docs/decyzje.md`: dopisane rewizje i skróty SHA-256 dla Whispera medium i large-v3 (model.bin z LFS API HF, małe pliki policzone po pobraniu przypiętej rewizji). Wagi nie były pobierane na laptopie.
- [PROBLEM] otwarty: E5–E8 nie były uruchomione na RTX 3060 Ti ani na laptopie (brak GPU i modeli medium/large-v3). Jest tylko test z atrapami i `--dry-run`. Zamknę po przebiegu `--quick` na karcie.
- Pliki: `scripts/{rtx_session,eksperyment_skala,eval_wer_fleurs,download_models,measure_common,measure_video_samples,eval_detections}.py`, `tests/scripts/test_rtx_session_e5_e8.py`, `tests/scripts/test_download_models.py`, `docs/decyzje.md`, `README.md`. Pipeline i detektory bez zmian.
- Testy: `tests/scripts` zielone, ruff i mypy czyste (`check.ps1`: po poprawce testu `test_download_models` uruchomiłem tylko `tests/scripts`, ruff i format).

### 2026-12-21 · rtx_session: etapy E1–E4

- E1: `bench_gpu.py` GPU kontra `--force-cpu` (te same modele), alarm `ALARM E1` w rekordzie kroku `gpu` i w `E1/podsumowanie.json`, gdy GPU < 2× CPU (albo sesja GPU zgłosiła CPU). E2: nowy `scripts/ffmpeg_bench.py` (cuvid/CPU, nvenc/libx264, cały fragment 20 s, 720p/1080p/4K, skalowanie powiększające oznaczone jako syntetyczne, kopie w katalogu tymczasowym poza repo, sprzątane). E3: `measure_pipeline.py` 3 rozdzielczości × gpu/dev, próbkowanie nvidia-smi i CPU co 1 s (CPU przez ctypes/`/proc/stat`, bez nowych zależności), RTF, szacunek dla 138 s i 30 min, wniosek GPU/CPU-bound (GPU-Util < 40% przy CPU > 80%). E4: `bench_gpu.py --scenario parallel|sequential`, Whisper small/medium/large-v3 `int8_float16`, wynik „mieści się w 8 GB: tak/nie/nieznane”.
- Naprawiono: `parse_nvidia_smi` (VRAM całkowity z wiersza `x MiB / y MiB`), profil E4 (rodzic bez sesji ORT — linie `ACTUAL_PROFILE` procesów roboczych są przekazywane i łączone), nadpisywanie artefaktów quick/pełnych, kolizja nazw artefakt/rekord kroku (E3/E4 w `raw/`).
- [ODSTĘPSTWO] E2 ma `profil_zadany = n/d` (ffmpeg nie używa ORT), więc nie ma dowodu `ACTUAL_PROFILE`; dowodem jest kod wyjścia wariantów cuvid/nvenc. Pomiar CPU w E1 to `--profile gpu --force-cpu`, nie profil `dev` (inne modele).
- Pliki: `scripts/{rtx_session,ffmpeg_bench,bench_gpu}.py`, `tests/scripts/test_rtx_session_e1_e4.py`, `README.md`. Pipeline i detektory bez zmian.
- Testy: `tests/scripts` wszystkie zielone (atrapy), ruff i mypy OK. Przebieg E1–E4 na RTX 3060 Ti: niesprawdzony (brak karty na laptopie).

### 2026-12-21 · orkiestrator sesji RTX

- Dodany `scripts/rtx_session.py` (E0–E9, `--only`/`--skip`/`--dry-run`/`--quick`/`--force`, wznawianie, zapis atomowy). Skrypty pomiarowe wypisują `ACTUAL_PROFILE`; brak CUDA w E0 kończy się błędem, bez cichego CPU.
- [ODSTĘPSTWO] wyniki w `docs/pomiary/rtx_session/<data>/`; bez `rtx_session.ps1` (szczegóły w sekcji odstępstw).
- Pliki: `scripts/{rtx_session,rtx_preflight,eval_wer_fleurs,measure_common}.py`, rozszerzenia flag w skryptach pomiarowych, `tests/scripts/test_rtx_session.py`, `tests/scripts/test_measure_common.py`, `README.md`, `docs/pomiary/README.md`, `.gitignore`, `STATUS.md`. Pipeline i detektory bez zmian.
- Testy: `scripts\check.ps1` kod 0 (doctor 0 braków / 1 uwaga `ANON_SECURITY_DIR`; pytest 357 zaliczonych, 1 pominięty; ruff i mypy OK; node 47/47). W tym `tests/scripts/test_rtx_session.py` i `test_measure_common.py`. `--dry-run` na laptopie: kod 0, czasy „nieznany”. `E0` na laptopie: kod 1 (brak CUDA / Whisper small), z komendą naprawy. Pełna sesja na RTX niesprawdzona.

### 2026-12-20 · uzgodnienie z `PLAN_TYDZIEN5.md` sekcja 0

- Plik planu tygodnia 5 jest w repo. Sekcja 0 przejrzana względem `STATUS.md`: wykreślono przegląd STATUS (pkt 11); dopisano stan częściowy pomiarów RTX (pkt 5), domknięcia demo (pkt 10) oraz G1 zrobione / G2–G3 otwarte (pkt 12). W sekcji 1 wykreślono wpięcie `authorize_restore`.
- W `STATUS.md` wymagania tygodnia 5 wskazują sekcję 1; zaległości z tygodnia 4 wskazują sekcję 0. RTSP zostaje na tydzień 6.
- Pliki: `PLAN_TYDZIEN5.md`, `STATUS.md`. Kod bez zmian. Testów nie uruchamiano.

### 2026-12-20 · zamknięcie tygodnia 4

- Tydzień 4 zakończony, demo przeprowadzone. Kontrakt v0.7. Gałąź `a/tydzien-5` od tagu `tydzien-4` (`4eb4dfd`).
- Dziennik tygodnia 4 (poza trzema poprzednimi wpisami) przeniesiony do `docs/archiwum_status.md`.
- Zamknięte [PROBLEM]: zadania zapasowe, lista GUI/`GET /jobs`, poprawki R-gui, DoD pkt 1. Dowody w sekcji „Otwarte problemy”.
- `node --test tests/gui/*.test.js`: 47/47. Kod bez zmian w tej sesji.
- Fraza do raportu: Demo bety: API z przetwarzaniem w tle, korekta i podgląd w GUI.
- Przeniesione pozycje: `PLAN_TYDZIEN5.md` sekcja 0.

### 2026-12-20 · Poprawki R-gui (v0.7)

- **[ODSTĘPSTWO]** Za zgodą użytkownika praca na `tmp/test-c-gui` zamiast `fix/stabilizacja`, na bieżącym kontrakcie v0.7. Bez zmian API.
- `GET /jobs` po logowaniu, odświeżanie co 5 s przy aktywnych zadaniach, bezpieczne nazwy, statusy i otwieranie szczegółów. `message_pl` z zapasem, po renderze ponowne pobranie detekcji, raportu i podglądu. Typ maski wspólny dla myszy i klawiatury, skip-link i etykiety mediów.
- Pliki: `src/gui/{app.js,logic.js,index.html,styles.css,i18n_pl.json}`, `tests/gui/jobs.test.js`, `scripts/check.ps1`, `STATUS.md`.
- `scripts\check.ps1` kod 0: doctor 25 sprawdzeń (0 braków, 1 uwaga: nie ustawiono `ANON_SECURITY_DIR`), pytest 343 zaliczone, 1 pominięty, 555 poza wyborem; Ruff OK (format 179 plików), mypy OK (50 plików). Node 24.16.0 w bramce i osobno `node --test`: 47/47 z 3 plików (logic 32, jobs 11, wcag 4).
- Dowody Node: „Logowanie → Zadania: textContent dla <img onerror>, zmiana statusu i koniec odświeżania”, „Otwórz i render: ponowne pobranie wykryć, raportu i podglądu”. DOM i HTTP symulowane; problemy demonstracji na `main` pozostają otwarte do integracji i próby na nagraniach.

### 2026-12-20 · R-gui: przegląd `c/gui-t3-4` względem `main`

- Zakres: ekran przeglądu, raport, logowanie/sesja, WCAG, testy node. Kod gałęzi C nie był zmieniany. Kontrakt gałęzi: v0.4; bieżący: v0.7 (prompt przeglądu mówił v0.5).
- Zmiany kontraktu v0.4→v0.7: v0.5 restore/`restore_no_mapping`; v0.6 maskery i publikacja (API); v0.7 `GET /jobs`, 409 `preview_stale`/`render_in_progress`. GUI nie narusza zakazu `innerHTML` przy `display_name`, bo listy zadań w ogóle nie pokazuje. Przy approve 409 GUI pokaże `message_pl`, jeśli przycisk nie był zablokowany lokalnie.
- Zgodne z API: login/logout, upload, polling `GET /jobs/{id}`, `warnings`, `preview-link` + `/preview/{token}`, PATCH/POST detekcji, `POST /render`, approve/reject, raport. Token sesji tylko w pamięci (Bearer). Brak `innerHTML`/`localStorage`/`sessionStorage`.
- Testy na gałęzi (`5f0e9fc`, worktree): `scripts\check.ps1` kod 0 (pytest 176 zaliczone, 2 pominięte; ruff; mypy; node 32/32). `node --test` 36/36 (w tym `tests/gui/wcag.test.js`). Bramka gałęzi nie uruchamia `wcag.test.js`. Suchy merge do `main` i do `a/tydzien-4` bez konfliktów.
- Nie sprawdzono w tej sesji: klikania GUI w przeglądarce na prawdziwym API A4.1, NVDA, axe.
- \[PROBLEM\] GUI bez `GET /jobs` i bez `message_pl` przy `error` · otwarty
- \[PROBLEM\] WCAG: checklista i `contrast_check.js` nie mierzą faktycznych kolorów GUI · otwarty
- Decyzja: **merge po poprawkach**.
- Pliki: tylko `STATUS.md`.
- Fraza do raportu: Gałąź GUI ma ekran przeglądu i testy node na zielono, ale przed merge musi wczytywać listę zadań, pokazywać powód błędu i poprawić dowody WCAG.

### 2026-12-20 · Poprawki po przeglądzie bety — v0.7

- \[PROBLEM\] API · rozwiązany: `test_approve_blocks_stale_preview_and_active_render` sprawdza oba 409 i brak publikacji. `test_upload_correct_render_approve_restore` (dev, 5 s z `video1.mp4`, 720p) potwierdza 409 po masce ręcznej, po renderze 200, identyczność opublikowanego pliku z podglądem i spadek średniej różnicy sąsiednich pikseli w obszarze maski poniżej połowy wartości sprzed renderu.
- \[PROBLEM\] Niespójność decyzji · rozwiązany: `test_decision_survives_restart` dla approve i reject sprawdza `state.json`, ponowny start aplikacji z nowym magazynem oraz GET szczegółów i listy. `test_migrate_legacy_decision_on_restart` potwierdza przeniesienie obu decyzji z v0.6.
- \[PROBLEM\] `GET /jobs` 405 · rozwiązany po stronie API: `test_list_jobs_requires_session`, `test_list_jobs_order_filter_and_limit`, `test_list_jobs_default_and_max_limit`, `test_list_jobs_shared_html_as_text_and_no_paths` przeszły. GUI poza zakresem; DoD pkt 1 pozostaje otwarty.
- \[PROBLEM\] Beta/DoD pkt 4 · rozwiązany: `real_worker` zostawiał rejestrację audio i wideo. E2E → `test_register_does_not_run_on_import` przed poprawką: 1 zaliczony, 1 błąd; po globalnej fixture autouse i sprawdzeniu pierwszego importu w podprocesie: 2/2, również w pełnym przebiegu.
- \[PROBLEM\] Test `test_get_is_pure_and_repeatable` · rozwiązany: podczas próby równoległej kolejka podjęła `queued` między odczytami. Test zatrzymuje kolejkę na czas kontroli GET; przeszedł w `-Full`.
- **Weryfikacja:** `scripts\check.ps1 -Full`, dev, Python 3.13.2, kod 0 (1639 s). Doctor 0 braków, 1 uwaga (`ANON_SECURITY_DIR` nieustawiony, dym używa katalogu tymczasowego). Pytest domyślny 343 zaliczone / 1 pominięty, pełny 895 zaliczonych / 4 pominięte (1435,31 s). Ruff, format i mypy OK, node 14/14, `smoke_api.py` 27/27 (w tym lista 200 i approve 409 przed renderem).
- **Pliki:** `src/api/{errors,main,queue,schemas,store}.py`, `src/core/jobstate.py`, `tests/api/{test_e2e_job,test_list_jobs,test_preview_render,test_state_machine}.py`, `tests/conftest.py`, `tests/audio/test_io_safety.py`, `scripts/smoke_api.py`, `CONTRACTS.md`, `AGENTS.md`, `README.md`, `STATUS.md`. Ujednolicono wymaganie „Python 3.11 lub nowszy (sprawdzone na 3.13)”.
