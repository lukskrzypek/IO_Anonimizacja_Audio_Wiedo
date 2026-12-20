# CONTRACTS.md – kontrakty między modułami (wersja robocza v0.7)

> **Changelog**
> - **v0.7 (2026-12-20, beta):** dodano `GET /jobs` dla całego zalogowanego zespołu, błędy 409 `preview_stale` i `render_in_progress` przy publikacji oraz wspólny zapis decyzji w `state.json`. Dotyczy A (core, worker) i C (API, GUI); bez zmian interfejsów B. Szczegóły w sekcji 13.
> - **v0.6 (2026-12-19, A4.1b):** rejestr `core.registry` dostaje maskery renderu: `register_video_masker` / `get_video_masker` (`(input, output, detections) -> int`) i `register_audio_masker` / `get_audio_masker` (`(input, output, detections) -> None`). `core.render_job` nakłada maski na ORYGINAŁ wg aktualnych detekcji (poza `rejected`) i woła `save_originals`. `save_detection_mappings` zapisuje mapowanie nowej maski ręcznej bez ruszania manifestu. API/worker nie importują wnętrzności `vision`/`audio`. Dotyka B (audio: `register()` podpina `apply_detections`) i C (API, worker). Szczegóły w sekcji 12.
> - **v0.5 (2026-12-14, A3.3):** `vision.extract_original_patches` zwraca kawałki o kluczach `det_id.pNNNN` (blob = nagłówek `ANP1` + MKV); `run_pipeline(..., job_id=None)` zapisuje oryginały; nowe `core.save_originals` i `core.restore_original` jest realne (API woła tylko ją, 409 `restore_no_mapping`, 501 usunięte). Dotyka B (`security`: tylko użycie `save_mapping`/`load_mapping`/`audit`, bez zmian API) i C (API). Szczegóły w sekcji 11.
> - **v0.4 (2026-12-12):** `core.restore_original(session, job_id, totp_code)` sam woła `authorize_restore`; podgląd z krótkotrwałym tokenem (`preview-link`, `/preview/{token}`); `POST /jobs/{id}/render`; pole `preview_stale`; uwaga o bbox bez śledzenia. Szczegóły w sekcji 10.
> - **v0.3 (2026-12-12):** decyzje stabilizacyjne, szczegóły w sekcji 9 (konta i sesje, `authorize_restore`, zasady API, upload, typy wspólne, zakresy, id detekcji, `voice_mode=modify`, `warnings`).
> - v0.2: dodano `authorize_restore` (sekcja 5), endpointy transmisji `/streams` i ponowne 2FA przy `restore` (sekcja 6).

Zmiany tylko po uzgodnieniu całego zespołu. Po każdej zmianie podnieś wersję i powiadom osoby B i C,
bo ich paczki zadań zawierają kopię tego pliku.

## 1. Konfiguracja zadania (`JobConfig`)
```json
{
  "scope": ["face", "txt", "audio"],
  "voice_mode": "mute",
  "reporter_photos": ["path/a.jpg"],
  "retention_days": 14,
  "language": "pl"
}
```
- `scope`: dowolna niepusta kombinacja `face`, `txt`, `audio`.
- `voice_mode`: `mute` (wyciszenie) albo `modify` (zmiana częstotliwości głosu).
- `reporter_photos`: opcjonalne. Bez nich wyjątek nie jest stosowany.
- `retention_days`: 5–30. `language`: `pl` lub `en`.

## 2. Detekcja (`Detection`) – wspólny format wideo i audio
```json
{
  "id": "det_0001",
  "type": "face",
  "start_ms": 12000,
  "end_ms": 15400,
  "bbox": [0.31, 0.22, 0.08, 0.12],
  "track_id": 3,
  "confidence": 0.94,
  "label": null,
  "status": "auto"
}
```
- `type`: `face` | `plate` | `text` | `speech_pii` | `voice`.
- `bbox`: `[x, y, w, h]` znormalizowane 0–1, lewy górny róg. Dla audio `null`.
- `label` (opcjonalnie): rodzaj danych osobowych, np. `phone`, `pesel`, `email`, `name`.
- `status`: `auto` | `approved` | `rejected` | `manual` (dodane ręcznie przez redaktora).
- Czas w milisekundach od początku materiału.
- **Uwaga (v0.4):** do tygodnia 5 (śledzenie) `bbox` detekcji wideo opisuje sumę ramek całego odcinka, nie pozycję w danej klatce.

## 3. Moduł audio (`src/audio`)
```python
def process_audio(input_path: str, output_path: str, config: JobConfig) -> list[Detection]
```
Wejście to plik audio (WAV lub MP3, wyciągnięty z wideo przez `core`). Wyjście to przetworzony plik audio i lista detekcji
typu `speech_pii` albo `voice`. Fragmenty oryginału (do odzyskania) zwraca osobno:
```python
def extract_original_segments(input_path: str, detections: list[Detection]) -> dict[str, bytes]  # det_id -> bajty
```

## 4. Moduł wideo (`src/vision`) – dla informacji
```python
def process_video(input_path: str, output_path: str, config: JobConfig) -> list[Detection]
def extract_original_patches(input_path: str, detections: list[Detection]) -> dict[str, bytes]
# v0.5: klucze to `det_id.pNNNN` (kawałki po <= restore_part_seconds); dla długich materiałów iterator:
def iter_original_patches(input_path, detections, settings=None, profile_name=None, workdir=None) -> Iterator[tuple[str, bytes]]
```

## 5. Bezpieczeństwo (`src/security`)
```python
def encrypt_blob(data: bytes, key: bytes, aad: bytes = b"") -> bytes   # AES-256-GCM, nonce dołączony na początku
def decrypt_blob(blob: bytes, key: bytes, aad: bytes = b"") -> bytes
def derive_key(passphrase: str, salt: bytes) -> bytes                  # 32 bajty (scrypt albo argon2)

def save_mapping(job_id: str, det_id: str, blob: bytes) -> None         # zapis zaszyfrowany lokalnie
def load_mapping(job_id: str, det_id: str) -> bytes

def create_user(login: str, password: str) -> str                       # zwraca sekret TOTP (do kodu QR)
def authenticate(login: str, password: str, totp_code: str) -> Session  # wyjątek przy błędzie
def audit(event: str, user: str, job_id: str | None, details: dict) -> None  # log, bez danych osobowych
def authorize_restore(session: Session, job_id: str, totp_code: str) -> None  # wyjątek, jeśli brak roli `authorized` lub zły kod 2FA; zapisuje audit("restore", ...)
```
Podział odpowiedzialności przy odzyskiwaniu: **autoryzację** (`authorize_restore`, rola, ponowne 2FA, audyt) robi B (`security`), a **mechanikę odtworzenia** (`restore_original(session, job_id, totp_code)` w `core`, od v0.4: odszyfrowanie fragmentów i złożenie materiału) robi A. `restore_original` sam wywołuje `authorize_restore` przed jakimkolwiek odszyfrowaniem (jedno źródło prawdy, patrz sekcja 10 a).

## 6. API (GUI ↔ core), FastAPI
| Metoda | Ścieżka | Opis |
|---|---|---|
| POST | `/auth/login` | login + hasło + kod 2FA, zwraca sesję |
| POST | `/jobs` | plik lub adres RTSP + `JobConfig`, zwraca `job_id` |
| GET | `/jobs` | (v0.7) lista zadań zespołu od najnowszych, opcjonalnie `?status=…&limit=…` |
| GET | `/jobs/{id}` | status: `queued`, `running`, `review`, `published`, `rejected`, `error` + postęp 0–100 + `warnings` + `preview_stale` (v0.4) |
| POST | `/jobs/{id}/preview-link` | (v0.4) link do podglądu: `{"url": "/preview/<token>", "expires_in": 300}` |
| GET | `/preview/{token}` | (v0.4) anonimizowany wynik, bez nagłówka Authorization, z Range |
| POST | `/jobs/{id}/render` | (v0.4) 202, ponowne nałożenie masek na oryginał wg aktualnych detekcji |
| GET | `/jobs/{id}/detections` | lista `Detection` |
| PATCH | `/jobs/{id}/detections/{det_id}` | zmiana `status`/`bbox` (korekta redaktora) |
| POST | `/jobs/{id}/detections` | dodanie maski ręcznej (`status: manual`) |
| POST | `/jobs/{id}/approve` | zatwierdzenie i publikacja aktualnego podglądu; 409 podczas renderu lub po niezastosowanych zmianach |
| POST | `/jobs/{id}/reject` | odrzucenie zadania w przeglądzie |
| POST | `/jobs/{id}/restore` | odzyskanie oryginału: body `{"totp_code": "123456"}`, tylko rola `authorized` |
| GET | `/jobs/{id}/report` | statystyki pliku (JSON) |
| GET | `/reports/global` | statystyki globalne (`?format=csv` dla CSV) |
| POST | `/streams` | start transmisji: `{"rtsp_in": "rtsp://...", "rtsp_out": "rtsp://...", "config": JobConfig}`, zwraca `stream_id` |
| GET | `/streams/{id}` | status transmisji (schemat niżej) |
| GET | `/streams/{id}/detections` | wykrycia od `?since_ms=` (dla podglądu na żywo) |
| POST | `/streams/{id}/stop` | zatrzymanie transmisji |

### Status transmisji (`GET /streams/{id}`)
```json
{"status": "running", "latency_ms": 8200, "fps": 24.0, "detections_total": 17, "error": null}
```
`status`: `starting` | `running` | `stopped` | `error`. `latency_ms` to opóźnienie end-to-end (cel ≤ 15000).

## 7. Raport pliku
```json
{"file": "reportaz_01.mp4", "faces": 4, "plates": 2, "text": 3, "speech": 5, "anonymized_total": 14}
```

## 8. Błędy walidacji (komunikaty dla użytkownika po polsku)
Nieobsługiwany format/kodek, materiał dłuższy niż 30 min, rozdzielczość poza 720p–4K, retencja poza 5–30 dni, brak 2FA.
Moduły zgłaszają je jako wyjątek `ValidationError(code, message_pl)`.

## 9. Ustalenia v0.3
Obowiązują ponad wcześniejszymi sekcjami, tam gdzie się z nimi różnią.

**a) Konta.** `create_user(login: str, password: str, role: str = "editor") -> str` (zwraca sekret TOTP); `role`: `"editor"` | `"authorized"`.
Konta zakłada się tylko lokalnie skryptem `scripts/create_user.py`. API nie ma endpointu tworzenia kont.

**b) Sesje.** `authenticate(login, password, totp_code) -> Session` (pola: `token`, `login`, `role`, `expires`).
`get_session(token: str) -> Session`: wyjątek, gdy sesja wygasła lub została unieważniona; rola jest czytana z bazy, nie z tokenu.
`logout(token: str) -> None` unieważnia sesję.

**c) Odzyskiwanie.** `authorize_restore(session, job_id, totp_code) -> None` wymaga roli `authorized` (czytanej z bazy) i kodu TOTP
z NOWEGO kroku czasu (innego niż użyty przy logowaniu). Zapisuje `audit("restore", ...)` także przy odmowie (`restore_denied`).

**d) API.**
- Każdy endpoint poza `POST /auth/login` wymaga nagłówka `Authorization: Bearer <token>`.
- Każdy błąd ma kształt `{"code": "...", "message_pl": "..."}` na najwyższym poziomie (bez klucza `detail`).
- Nowy endpoint `POST /jobs/{id}/reject`.
- Metody GET nie mają efektów ubocznych.
- `job_id` jest nieprzewidywalny: `job_` + 12 znaków hex.
- `POST /jobs/{id}/restore` zwraca 501 z `code: "restore_unavailable"`, dopóki nie istnieje `core.restore_original`
  (nigdy `restored: true` bez odszyfrowania).
- `?format` przyjmuje tylko `json` lub `csv`.
- `POST /streams` przyjmuje wyłącznie adresy `rtsp://`.

**e) Upload.** Tylko MP4, MOV i MP3. Limit `max_upload_bytes` z profilu (domyślnie 2 GB), egzekwowany w trakcie zapisu strumienia.
Sprawdzenie sygnatury kontenera oraz `validate_media`.

**f) Typy wspólne.** `Detection` = `core.types.Detection`, `JobConfig` = `core.config.JobConfig`,
`ValidationError` = `core.errors.ValidationError`. Moduły nie mają własnych kopii ani „atrap typów".

**g) Zakresy (`scope`).** `face` obejmuje twarze i tablice, `txt` to tekst w kadrze (OCR), `audio` to mowa i głos.

**h) Id detekcji.** Niepusty, unikalny w obrębie zadania; prefiksy: `det_v` (wideo), `det_a` (audio), `det_m` (ręczne).

**i) `voice_mode=modify`.** Do tygodnia 5 backend zwraca `ValidationError("voice_mode_unavailable", <komunikat po polsku>)`,
a GUI wyłącza tę opcję.

**j) Ostrzeżenia.** Wynik pipeline ma pole `warnings: list[str]` (np. `plates_inactive`, `audio_stub`, `video_stub`).
API zwraca je w `GET /jobs/{id}`, a GUI je pokazuje.

## 10. Ustalenia v0.4
Obowiązują ponad wcześniejszymi sekcjami, tam gdzie się z nimi różnią.

**a) Odzyskiwanie: jedno źródło prawdy.** `core.restore_original(session, job_id, totp_code)` sam woła `security.authorize_restore`
(jedno wywołanie). Dopóki tej funkcji nie ma, API zostaje przy: `authorize_restore`, potem 501 `restore_unavailable`.
Gdy powstanie (A3.3), API przestaje wołać `authorize_restore` samo i woła wyłącznie `restore_original`.

**b) Podgląd bez nagłówka Authorization** (element `<video>` go nie wysyła, a pobieranie całego pliku jako blob nie działa dla dużych plików).
- `POST /jobs/{id}/preview-link` (wymaga sesji) zwraca `{"url": "/preview/<token>", "expires_in": 300}`.
  Token: losowy, podpisany HMAC, krótkotrwały (5 min), powiązany z `job_id` i sesją, nieprzewidywalny.
- `GET /preview/{token}` zwraca anonimizowany wynik (`video/mp4` albo `audio/mpeg`), obsługuje Range (206),
  zwraca 410 po wygaśnięciu oraz 409 `{"code","message_pl"}`, gdy status zadania nie jest `review` ani `published`.
  Token niepoprawny lub podrobiony: 403 `preview_token_invalid`. Wygasły lub unieważniony: 410 `preview_token_expired`.
- Token nie może trafiać do logów dostępowych (maskuj ścieżkę `/preview/*`).
- CSP: dodane `media-src 'self'`. Wylogowanie unieważnia wydane tokeny.

**c) Render.** `POST /jobs/{id}/render` (202): ponowne nałożenie masek na ORYGINAŁ wg aktualnych detekcji.
Maskowane są detekcje o statusie `auto`, `approved`, `manual`; status `rejected` nie jest maskowany.
Status zadania: `review` -> `running` (postęp 0–100) -> `review`. 409 `job_not_in_review`, gdy zadanie nie jest w `review`.

**d) Podgląd jest nieaktualny do czasu renderu.** PATCH i POST detekcji nie zmieniają podglądu do momentu `render`.
`GET /jobs/{id}` ma pole `preview_stale: bool` (true, gdy są zmiany detekcji od ostatniego renderu).

**e) Uwaga o bbox.** Do tygodnia 5 (śledzenie) `bbox` detekcji wideo opisuje sumę ramek całego odcinka, nie pozycję w danej klatce.
## 11. Ustalenia v0.5 (A3.3: pseudonimizacja i odzyskiwanie)
Obowiązują ponad wcześniejszymi sekcjami, tam gdzie się z nimi różnią.

**a) Co jest zapisywane.** Tylko fragmenty spod masek i wyciszeń, nie cały plik. Wideo: dla każdej detekcji wideo (poza `rejected`)
wycinek obszaru maski (`pixel_region` z `mask_padding`) w klatkach `start_ms <= t_ms <= end_ms`, kodowany jako MKV (H.264 crf 12 `yuv444p`,
opcjonalnie `ffv1`), cięty na kawałki po `restore_part_seconds` (domyślnie 10 s; limit blobu `restore_max_blob_mb`, domyślnie 256 MB).
Blob: `ANP1` + długość nagłówka (4 B) + nagłówek JSON (obszar, pierwsza klatka, liczba klatek, fps, kodek) + bajty MKV.
Audio: WAV z `audio.extract_original_segments`, klucz `det_id`.

**b) Szyfrowanie.** Jedna warstwa: `security.save_mapping` (AES-256-GCM, podklucz HKDF z hasła głównego, AAD = `job_id` + `det_id`). `core` nie widzi kluczy
i nie wywołuje `encrypt_blob`. Wpis `_manifest` (JSON: plik wynikowy, kontener, klucze kawałków, zakresy audio, parametry dźwięku) zapisuje się
na końcu; brak manifestu = brak zadania do odzyskania.

**c) `core.save_originals(job_id, input_path, detections, output_path, *, audio_originals=None, audio_params=None) -> OriginalsSummary`.**
`run_pipeline(..., job_id=None)` woła ją po złożeniu wyniku (etap `save_originals` w `timings`); bez `job_id` nic nie jest zapisywane.
Zapis po edycji detekcji przez redaktora (render) należy do C i woła tę samą funkcję.

**d) `core.restore_original(session, job_id, totp_code, profile=None) -> Path`.** Najpierw `authorize_restore`, potem `load_mapping` i
odszyfrowanie, złożenie (obraz: nałożenie wycinków; audio: podmiana próbek od `round(start_ms * sr / 1000)`), wynik `<nazwa>_restored.<ext>` obok pliku
zanonimizowanego. Błędy: `ValidationError` `restore_no_mapping` (brak mapowania), `MediaError` `restore_corrupted` (zmanipulowany blob), `restore_output_missing`,
`restore_failed`; żaden nie zostawia pliku wynikowego. Audyt: `restore` (security), potem `restore_completed` albo `restore_failed` (tylko liczby i kody).

**e) API.** `POST /jobs/{id}/restore` woła wyłącznie `core.restore_original`; 501 `restore_unavailable` usunięte. Nowe odpowiedzi: 409 `restore_no_mapping`,
500 z kodem i komunikatem z `MediaError` (np. `restore_corrupted`).

## 12. Ustalenia v0.6 (A4.1b: render, korekta, publikacja)
Obowiązują ponad wcześniejszymi sekcjami, tam gdzie się z nimi różnią.

**a) Maskery w rejestrze.** Pipeline i render wołają tylko `core.registry`. `vision.video.register()` podpina `mask_video` (ustawienia z profilu). `audio.pipeline.register()` podpina `apply_detections`. `register_video` / `register_audio` zerują masker razem z atrapą (jak `*_originals`).

**b) `core.render_job(job_id, input_path, output_path, detections, config, profile=None, on_stage=None) -> PipelineResult`.** Walidacja, split, maskowanie wideo (gdy jest obraz i masker; inaczej kopia ścieżki), wyciszenie audio wg detekcji audio poza `rejected`, mux, `save_originals` na aktualnych detekcjach (odbudowa `_manifest` i kawałków). Zapis atomowy. Worker: `python -m src.core.worker <job_dir> --render`.

**c) `core.save_detection_mappings(job_id, input_path, detections) -> OriginalsSummary`.** Zapisuje wycinki/segmenty podanych detekcji (poza `rejected`) bez zmiany `_manifest`. Woła to API przy `POST /jobs/{id}/detections` (`status: manual`). Render i tak przebudowuje manifest przez `save_originals`.

**d) Publikacja.** `POST /jobs/{id}/approve` kopiuje wynik do `<ANON_DATA_DIR>/published/<job_id>/` i zapisuje `report.json`. `POST /jobs/{id}/reject` zmienia tylko status (retencja w tygodniu 5). Podgląd serwuje plik wynikowy zadania (po publikacji kopię z `published/`), bez próbki z `data/samples`.

## 13. Ustalenia v0.7 (beta: lista zadań i decyzje redaktora)

**a) `GET /jobs`** wymaga sesji Bearer (bez niej 401). Każdy zalogowany użytkownik widzi wszystkie zadania małego zespołu, niezależnie od roli i autora. Odpowiedź 200 to tablica JSON. Opcjonalny `status` przyjmuje jeden ze statusów `GET /jobs/{id}`. Po filtracji wyniki są sortowane malejąco po `created_at` (przy remisie malejąco po `job_id`) i ograniczane przez `limit` (domyślnie 50, od 1 do 100). Nieprawidłowy filtr lub limit: 422.

Każdy element zawiera wyłącznie `job_id`, `display_name`, `status`, `progress`, `created_at`, `updated_at`, `language`, `scope`, `warnings`, `preview_stale`. Czasy to sekundy Unix; `updated_at` uwzględnia ostatni zapis metadanych lub stanu. `language` i tablica `scope` pochodzą z `JobConfig`, `warnings` to kody. Bez ścieżek, danych kont, zdjęć reportera, detekcji i treści błędów.

`display_name` to sama nazwa pliku, zwykły tekst, także gdy zawiera znaczniki HTML. GUI wyświetla ją przez `textContent`, nigdy `innerHTML`. **Zespół musi używać nazw bez danych osobowych**: API usuwa ścieżkę, ale nie anonimizuje treści nazwy.

**b) `POST /jobs/{id}/approve`** publikuje tylko aktualny wynik w `review`. Podczas renderu zwraca 409 `{"code":"render_in_progress","message_pl":"Trwa nakładanie masek. Poczekaj na zakończenie renderowania."}` (pierwszeństwo przed `preview_stale`). Przy `preview_stale=true` w `review` zwraca 409 `{"code":"preview_stale","message_pl":"Zmiany nie są jeszcze zastosowane w podglądzie. Najpierw wybierz „Zastosuj zmiany”."}`. W obu przypadkach nie publikuje plików. Po renderze należy ponownie sprawdzić `preview_stale`, bo w trakcie mogły dojść kolejne zmiany.

**c) Stan końcowy.** `state.json` jest jedynym źródłem statusu dla API i workera. Po publikacji (`published`) lub odrzuceniu (`rejected`) API atomowo zapisuje decyzję z postępem 100. Przy starcie API przenosi wcześniejsze decyzje z `job.json.final_state` dla zadań pozostawionych w `review` przez v0.6. Odczyt GET nie zmienia stanu.
