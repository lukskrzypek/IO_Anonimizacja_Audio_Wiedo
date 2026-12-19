# STATUS.md – dziennik projektu anonimizacji audio-wideo

> Skrót stanu. Pełny dziennik do 2026-12-12: `docs/archiwum_status.md`. Źródła prawdy: `PLAN.md`, `CONTRACTS.md`, ten plik.

## Stan bieżący (nadpisuj)

- **Data:** 2026-12-19. **Tydzień:** 4. **Kontrakty:** v0.6. **Branch:** `a/tydzien-4`. Profil `dev`, Windows, `.venv` repo.
- **Nagrania prowadzącego:** `video1.mp4` i `video2.mp4` przechodzą `validate_media` (MP4, H.264, 1080p). Pipeline `face,txt,audio`, język `en`, profil `dev`: video1 1709 s (face 29, plate 4, text 76, speech_pii 0), video2 4621 s (face 197, plate 18, text 362, speech_pii 2), warnings brak. Opis bez danych osobowych: `docs/nagrania_prowadzacego.md`.
- **A4.1b:** render, korekta detekcji, podgląd, approve i restore działają na prawdziwych plikach (bez `render_stub` i bez próbki z `data/samples`). Worker `--render` nakłada maski na oryginał wg aktualnych detekcji. Approve kopiuje wynik do `<ANON_DATA_DIR>/published/<job_id>/` i zapisuje `report.json`. Restore woła wyłącznie `core.restore_original`.
- **A4.2b (demo):** `scripts/prepare_demo.py`, `precompute_demo.py`, `demo_check.py`, `docs/demo.md`. Katalogi pokazu: `data/demo-runtime/`, `data/demo-security/`, `data/demo-live/` (w `.gitignore`). Konta `editor` i `authorized` założone; hasła tylko w lokalnym `demo_credentials.json` (poza repo). Klip na żywo 10 s z video2. Zadań zapasowych jeszcze nie ma — `precompute_demo.py` nie był uruchamiany (CPU: video1 ok. 28 min, video2 ok. 77 min).
- **Ta sesja:** `tests/scripts/test_demo_scripts.py` 9 zaliczonych; `ruff` na skryptach demo czysty. `prepare_demo.py` i ponowne uruchomienie (konta pominięte) OK. `demo_check.py`: 1 BRAK (port 8000 zajęty), 2 UWAGA (brak zadań zapasowych).
- **Dym API** (profil `dev`, klip 5 s z `video1.mp4`): 7 detekcji, odrzucenie, maska ręczna, render 202 → `review` z `preview_stale=false`, podgląd 200 i Range 206, approve i pliki w `published/`, restore editor 403, zły kod 403, nowy kod 200.
- **Ocena:** API tygodnia 4 na kontrakcie v0.6 dla plików. GUI nie jest jeszcze dopasowane do `message_pl`. Na nagraniach prowadzącego wagi tablic i tekstu były aktywne (brak `plates_inactive` / `txt_inactive`); skuteczność bez GT niezmierzona. RTSP niezaczął się. `security.delete_mappings` nie istnieje.
- **Ryzyko:** `POST /approve` przy `preview_stale=true` nie jest blokowane (kontrakt nie ma kodu 409 `preview_stale`). Odrzucone detekcje zostawiają zaszyfrowane fragmenty w magazynie do retencji FR-13; manifest po renderze ich nie wskazuje, więc restore ich nie używa.
- **GPU (2026-12-14, RTX 3060 Ti 8 GB, profil `gpu`):** pomiary w tabeli „Pomiary”. Tablice: brak wag, n/d.
- **Fraza do raportu (A4.2b):** Jest skrypt przygotowania pokazu, pre-flight i scenariusz w `docs/demo.md`; pełne nagrania na CPU zostają na wynik zapasowy z nocy, a na żywo idzie 10 s samego audio.
- **Fraza do raportu (nagrania prowadzącego):** Oba nagrania EN przeszły walidację i pipeline na CPU; video1 ma ucięty obraz i błędy H.264, a bez GT nie da się podać skuteczności masek.
- **Fraza do raportu (A4.1b):** Redaktor może poprawić detekcje, ponownie nałożyć maski na oryginał, obejrzeć prawdziwy wynik, zatwierdzić kopię do `published/` i odzyskać oryginał po 2FA; dym API 25/25, E2E na klipie 5 s przeszedł.
- **Fraza do raportu (GPU):** Na RTX 3060 Ti YuNet daje 17,7 kl./s w 1080p i 7,7 kl./s w 4K (z kafelkowaniem), NVENC działa (4K: 58,6 kl./s wobec 40,5 kl./s libx264), a YuNet i Whisper small mieszczą się razem w 8 GB z dużym zapasem (szczyt 2,4 GB); tablice niezmierzone (brak wag).

## Status modułów

| Moduł | Właściciel | Stan | Testy | Uwagi |
| :---- | :---- | :---- | :---- | :---- |
| core | A | działa na próbce | w 636 zaliczonych | `register_all` przy starcie CLI; atrapy dają `warnings` |
| vision | A | w toku | j.w. | YuNet na CPU; tablice `[]`; H.265, pion, syntetyczne 4K na CPU |
| stream | A | nie rozpoczęto | — |  |
| audio | B | działa na próbce | j.w.; 2 pominięte bez próbek env | Whisper base, CPU; `modify` to błąd do tyg. 5 |
| security | B | działa na próbce | w zestawie slow; 1 pominięty (0600) | sesje, `authorize_restore`, potem `load_mapping`; retencja otwarta |
| api \+ gui | C | w toku | domyślne pytest 321 + E2E slow; GUI w tej sesji niesprawdzone | API A4.1b: prawdziwy render, podgląd, publikacja, restore; WCAG czytnikiem niesprawdzone |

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
| FR-10 | Odzyskanie oryginału | działa na próbce | `core.restore_original`; E2E i dym: restore 200 po approve |
| FR-11 | Zakres Face/TXT/Audio | w toku | CLI `--scope`; sam `audio` nie woła wideo (test) |
| FR-12 | Podgląd i publikacja | działa na próbce | podgląd z `output.<ext>`, approve kopiuje do `published/`; GUI wg v0.3 |
| FR-13 | Retencja 5–30 dni | nie rozpoczęto | pole w konfiguracji jest; kasowania plików nie ma |
| FR-14 | CSV | w toku | `GET /reports/global?format=csv` (testy i dym) |
| NFR | WCAG, AES, 2FA, wydajność | częściowo | AES-GCM i TOTP w testach; audyt WCAG otwarty; GPU niezmierzone |

## Otwarte problemy

- \[PROBLEM\] 2026-12-19 · gui/demo · GUI po zalogowaniu nie wczytuje wcześniejszego `job_id`, nie odtwarza wyniku przez `preview-link` i nie ma „Zastosuj zmiany” (`POST /render`). Zadania zapasowe są na dysku i w API, ale przegląd z samego GUI po restarcie nie przejdzie · obejście w `docs/demo.md` (API albo nagranie ekranu) · otwarty
- \[PROBLEM\] 2026-12-19 · demo · zadania zapasowe video1/video2 nie są jeszcze policzone · `python scripts/precompute_demo.py` na noc · otwarty
- \[PROBLEM\] 2026-12-19 · próbki · `video1.mp4`: obraz ok. 41 s przy dźwięku ok. 129 s oraz błędy dekodowania H.264 (`Invalid NAL unit size`); `validate_media` przepuszcza plik, bo patrzy na długość kontenera · pipeline na oryginale zakończył się kodem 0 · obejście: ponowny eksport albo kopia ffmpeg obok pliku (komenda w `docs/nagrania_prowadzacego.md`, niesprawdzona) · otwarty
- \[PROBLEM\] 2026-12-19 · audio · na nagraniach prowadzącego `find_pii` dał 0 i 2 zakresy `name`, a w transkrypcie jest więcej imion i nazwisk (część bez wielkiej litery, same nazwiska) · hipoteza: reguły i krótka lista imion · otwarty
- \[PROBLEM\] 2026-12-19 · vision · arkusz kontrolny: część twarzy w tle bez maski, napisy w belkach często nadal czytelne; 4 i 18 detekcji tablic na materiale bez widocznych tablic · brak GT, skuteczność niezmierzona · otwarty
- \[PROBLEM\] 2026-12-19 · security · brak `security.delete_mappings`: `PATCH` ze `status=rejected` zostawia zaszyfrowane fragmenty (`det_id`, `det_id.pNNNN`) w magazynie do retencji FR-13. Manifest po renderze ich nie wskazuje, więc `restore` ich nie używa. W kodzie `# TODO(delete_mappings)` w `src/api/main.py` · otwarty
- \[PROBLEM\] 2026-12-12 · gui · WCAG: brak czytnika, axe i wizualnego fokusu; 1.1.1, 1.4.3, 2.1.1 (poza zakładkami), 2.4.1, 2.4.7 odznaczone w `docs/wcag_checklist.md` · otwarty
- \[PROBLEM\] 2026-12-11 · security · kasowanie mapowań pod retencję FR-13 · otwarty  
- \[PROBLEM\] 2026-12-12 · audio · FR-07 i luki recall (liczby słowne, mówiony e-mail) zmierzone tylko na TTS · logiki nie zmieniano · otwarty  
- \[PROBLEM\] 2026-12-12 · audio · metryka `eval_audio_pii.py` (próg 0,85, własne słowa kluczowe) jest wstępna · otwarty  
- \[PROBLEM\] 2026-12-11 · vision · recall twarzy niezmierzony (brak GT na prawdziwych nagraniach); maska zakrywa tylko to, co detektor zwróci. Na laptopie 2026-12-19 wagi tablic były obecne (pipeline bez `plates_inactive`); skuteczność tablic nadal niezmierzona · otwarty  
- \[PROBLEM\] 2026-12-14 · vision · etykieta `nvenc=unverified_on_gpu` w logu `choose_encoder` (`src/vision/video.py` ok. l. 375, test `tests/vision/test_video_formats.py` ok. l. 247) jest stała i po sprawdzeniu NVENC na RTX nieaktualna · kodu pipeline nie ruszano · do decyzji A · otwarty  
- \[PROBLEM\] 2026-12-14 · scripts · `download_models.py --profile gpu`: skrót SHA-256 YuNet się nie zgadza (jest 0b6ceccb…), bo `raw.githubusercontent.com` zwraca wskaźnik Git LFS (131 B), nie model · ten sam commit przez `media.githubusercontent.com` daje 232 589 B i skrót zgodny z `docs/decyzje.md` · obejście w README, skryptu nie zmieniano · otwarty  
- \[PROBLEM\] 2026-12-14 · środowisko (maszyna z RTX) · `SSLKEYLOGFILE` wskazuje na potok AVG (`\\.\avgMonFltProxy\…`): HTTPS z Pythona daje `PermissionError` · pomaga `Remove-Item Env:SSLKEYLOGFILE` w sesji · otwarty (konfiguracja maszyny)  
- \[PROBLEM\] 2026-12-14 · pomiar · FPS i VRAM tablic (YOLOX-s) niezmierzone: brak wag, detektor to atrapa · po treningu `bench_gpu.py --plate-model` · otwarty  
- \[PROBLEM\] 2026-12-14 · pomiar · próbki GPU syntetyczne (`testsrc2`, bez twarzy), karta współdzielona z pulpitem (ok. 0,9 GB VRAM na starcie), więc FPS to koszt modelu, nie skuteczność; NVDEC wolniejszy od dekodowania CPU (hipoteza: kopia klatek do RAM, niezweryfikowana) · powtórzyć na prawdziwym materiale w tyg. 6–7 · otwarty  
- \[PROBLEM\] 2026-12-14 · audio/repo · VAD Silero (`faster_whisper.vad`) na GPU niesprawdzony; w `.venv` z RTX jest tylko `onnxruntime-gpu` 1.32.0 · otwarty  

Zamknięte 2026-12-19: \[PROBLEM\] 2026-12-12 api „`POST /jobs` nie woła `run_pipeline`” — **rozwiązany**. Dowód: `tests/api/test_e2e_job.py::test_upload_correct_render_approve_restore` (upload → prawdziwy podproces → korekta → render → approve → restore 200), `python scripts/smoke_api.py` 25 PASS.

Zamknięte 2026-12-19: \[PROBLEM\] 2026-12-19 testy „restore w E2E daje 200 mimo atrapy `register_all`” — **rozwiązany**. Przyczyna: fixture brała `bootstrap.register_all` po autouse `_no_real_modules`, więc proces API nie miał `get_video_originals`. Dowód: `tests/api/test_e2e_job.py` rejestruje `vision.video.register` / `audio.pipeline.register` i asercja `get_video_originals() is not None`; test zaliczony.

Zamknięte 2026-12-14: \[PROBLEM\] 2026-12-11 gpu „pomiar RTX 3060 Ti odroczony” — **rozwiązany**. Dowód: `scripts/bench_gpu.py --profile gpu --samples 1080p 4k` wykonany na RTX 3060 Ti (`reports/bench_gpu.json`, tabela „Pomiary”); detekcja potwierdzona na `CUDAExecutionProvider` (po poprawce skrypt zgłasza fallback na CPU); NVDEC/NVENC zmierzone; scenariusze VRAM z Whisper small: „mieści się”. Bez tablic (osobny [PROBLEM]). Zamknięte też: \[PROBLEM\] 2026-12-12 vision „NVENC niesprawdzony na RTX” (próba jednej klatki `h264_nvenc` i `hevc_nvenc` kodem 0; transkodowanie NVENC zmierzone); zostaje tylko stała etykieta w logu (wyżej).  
- \[PROBLEM\] 2026-12-11 · vision · `extract_original_patches` (tyg. 3\) nie istnieje · otwarty  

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

1. Na noc: `python scripts/precompute_demo.py` (zadania zapasowe video1 i video2 do `review`). Przed pokazem zwolnić port 8000 i `python scripts/demo_check.py`.
2. C / plan B: GUI ma wczytać zadanie po restarcie, odtworzyć `/preview/{token}` i mieć „Zastosuj zmiany”; bez tego przegląd zapasowy z GUI nie przejdzie.
3. Prowadzący: odpowiedzi na pytania w `docs/nagrania_prowadzacego.md` (GT, zakres anonimizacji, próg odbioru, czy video1 jest ucięty).
4. B: dodać `security.delete_mappings` (kasowanie kluczy detekcji) i podpiąć w `PATCH` rejected; retencja FR-13.
5. A: A4.3 przegląd gotowości bety; nagranie ekranu jako zapas. Pomiar skuteczności po GT; śledzenie (tyg. 5); RTSP.
6. Zespół: czy approve przy `preview_stale=true` ma dostać 409 (wymaga zmiany kontraktu). Czas CPU 13×/33×: kafelki w `dev` są już wyłączone; na pokaz krótki fragment, bez zmiany configu bez zgody.

## Dziennik (najnowsze na górze)

### 2026-12-19 · A4.2b: skrypty i scenariusz demo

- Nowe: `scripts/demo_common.py`, `scripts/prepare_demo.py`, `scripts/precompute_demo.py`, `scripts/demo_check.py`, `docs/demo.md`, `tests/scripts/test_demo_scripts.py`.
- Zmienione: `.gitignore` (`data/demo-runtime/`, `data/demo-security/`, `data/demo-live/`), `README.md` (szybki start demo), `STATUS.md`.
- `prepare_demo.py`: konta `editor`/`authorized`, doctor 0 BRAK, klip 10 s. Drugie uruchomienie nie nadpisało kont. Hasła nie są w tym pliku.
- `demo_check.py`: modele, ffmpeg, miejsce, konta, nagrania, zegar OK; port 8000 zajęty (BRAK); brak zadań zapasowych (UWAGA).
- Pomiar: klip 10 s, zakres audio, język `en`, profil `dev`: 3 s.
- `precompute_demo.py` na pełnych nagraniach nieuruchamiany (czas CPU).
- Wynik testów: `tests/scripts/test_demo_scripts.py` 9 zaliczonych; ruff na plikach demo czysty.
- \[PROBLEM\] GUI nie otwiera zadań zapasowych po restarcie · otwarty
- \[PROBLEM\] brak policzonych zadań zapasowych · otwarty
- Czas video1/video2 > 3× długości: kafelki w `dev` już `enabled: false`; propozycja pokazu na krótkim fragmencie, bez zmiany configu.

### 2026-12-19 · analiza nagrań prowadzącego (video1, video2)

- Metadane, walidacja FR-01, arkusze kontaktowe, transkrypcja Whisper `base` EN, pipeline `face,txt,audio` profil `dev`. Pliki z treścią tylko w `data/samples/public/debug/` (poza repo).
- Nowe: `scripts/probe_samples.py`, `scripts/transcribe_samples.py`, `scripts/measure_video_samples.py`, `scripts/review_sheet.py`, `tests/scripts/test_review_sheet.py`, `docs/nagrania_prowadzacego.md`, `docs/pomiary/2026-12-19_laptop-cpu_video1.json`, `_video2.json`.
- Zmienione: `docs/pomiary/README.md`, `README.md`, `STATUS.md`. Próbki nie były commitowane.
- Wynik testów: `tests/scripts/test_review_sheet.py` 4 zaliczone; ruff na nowych skryptach czysty.
- \[PROBLEM\] video1: rozjazd A/V i błędy H.264 · otwarty
- \[PROBLEM\] recall PII mowy i kompletność masek na tych nagraniach · otwarty

### 2026-12-19 · A4.1b: prawdziwy render, korekta, podgląd, approve, restore

- Kontrakt v0.6: `src/core/registry.py` (maskery), `src/vision/video.py` i `src/audio/pipeline.py` (`register()`), `CONTRACTS.md` sekcja 12.
- Nowe: `src/core/render.py` (`render_job`), `tests/test_render.py`, `tests/api/test_endpoint_codes.py`.
- Zmienione: `src/core/restore.py` (`save_detection_mappings`), `src/core/worker.py` (`--render`), `src/core/jobstate.py`, `src/core/datadir.py` (`published/`), `src/api/{store,queue,main,previews}.py`, `scripts/smoke_api.py`, `README.md`, testy `tests/api/{conftest,test_preview_render,test_e2e_job,test_state_machine}.py`, `tests/test_job_queue.py`.
- Render: `POST` ustawia `render_requested`; kolejka startuje `python -m src.core.worker <job_dir> --render`; `rendered_version` pisze worker w `state.json`. Przerwany render po restarcie wraca do `review`. Awaria renderu: `error` z komunikatem po polsku, stary wynik zostaje.
- Podgląd tylko z pliku wynikowego (po publikacji kopia z `published/`); brak pliku: 404 `preview_file_missing`.
- Wynik testów: ruff i mypy czyste; domyślne pytest 321 zaliczonych, 1 pominięty; E2E slow 1 zaliczony; smoke 25 PASS.
- \[ODSTĘPSTWO\] atrapa renderu (`render_stub`, `RENDER_MOCK_SECONDS`) zamknięte. Dowód: `tests/test_render.py::test_reject_restores_region_and_manual_covers_it`, `tests/api/test_preview_render.py::test_render_202_body_and_no_stub_warning`, smoke „render wraca do review”.
- \[PROBLEM\] brak `security.delete_mappings` · otwarty (sekcja „Otwarte problemy”).
- Uwaga: approve przy `preview_stale=true` nie zwraca 409 (brak takiego kodu w kontrakcie).

### 2026-12-19 · A4.1a: `POST /jobs` → proces roboczy → `review` (gałąź `a/tydzien-4`)

- Nowe: `src/core/datadir.py` (`ANON_DATA_DIR`), `src/core/jobstate.py` (zapis atomowy JSON, `state.json`), `src/core/worker.py` (`python -m src.core.worker <job_dir>`), `src/api/queue.py` (jedno zadanie naraz), `scripts/run_server.py` (hasło przez `getpass`), `scripts/measure_upload.py`, testy `tests/test_job_queue.py`, `tests/test_upload_stream.py`, `tests/api/test_jobs_flow.py`, `tests/api/test_e2e_job.py`.
- Zmienione: `src/api/store.py` (magazyn na dysku zamiast pamięci i czasu), `src/api/main.py`, `src/api/schemas.py` (`message_pl`), `src/core/pipeline.py` (opcjonalny `on_stage`, bez zmiany zachowania), `scripts/doctor.py` (sprawdza `ANON_DATA_DIR`, `ANON_SECURITY_DIR`, `data_dir` profilu), `scripts/smoke_api.py`, `README.md`, `.env.example`, `.gitignore` (`data/runtime/`, `data/job-*/`), `docs/decyzje.md`, testy `tests/api/*` (atrapa rekordu i `FakeWorker` w `conftest`).
- Restart serwera: `running` → `error` „Przerwano.”; `queued` wznawiane po jednym wg `created_at`; brak wejścia lub uszkodzony rekord → `error` (powód w logu bez nazw plików).
- Render zostaje atrapą z ostrzeżeniem `render_stub` (wg ustaleń).
- Wynik testów: domyślne `pytest` 316 zaliczonych, 1 pominięty; `tests/api` (slow) 282 zaliczone; `smoke_api.py` 17 PASS; ruff, ruff format, mypy czyste.
- \[ODSTĘPSTWO\] `message_pl` w `GET /jobs/{id}` dla `error`: kontrakt v0.4 nie ma pola na komunikat błędu, a wymaganie „komunikat po polsku” nie ma innej drogi do GUI. Dodane jako pole opcjonalne (propozycja v0.4.1, do uzgodnienia z C).
- \[PROBLEM\] 2026-12-19 · api · API nadal woła `bootstrap.register_all()` przy starcie (import `cv2`, `faster_whisper`), bo `restore_original` potrzebuje zarejestrowanego nakładania obrazu. Modele nie ładują się w API (są leniwe, ładuje je worker), ale same importy tak · do decyzji A (osobna rejestracja tylko dla restore) · otwarty
- \[PROBLEM\] 2026-12-19 · testy · restore w `test_e2e_job.py` daje 200, mimo że fixture `_no_real_modules` podmienia `register_all` · zamknięty w A4.1b (fixture rejestruje prawdziwe `vision`/`audio` w procesie API)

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