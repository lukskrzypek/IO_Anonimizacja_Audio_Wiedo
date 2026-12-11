# CONTRACTS.md – kontrakty między modułami (wersja robocza v0.3)

> **Changelog**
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
Podział odpowiedzialności przy odzyskiwaniu: **autoryzację** (`authorize_restore`, rola, ponowne 2FA, audyt) robi B (`security`), a **mechanikę odtworzenia** (`restore_original(job_id)` w `core`: odszyfrowanie fragmentów i złożenie materiału) robi A. `restore_original` wywołuje `authorize_restore` przed jakimkolwiek odszyfrowaniem.

## 6. API (GUI ↔ core), FastAPI
| Metoda | Ścieżka | Opis |
|---|---|---|
| POST | `/auth/login` | login + hasło + kod 2FA, zwraca sesję |
| POST | `/jobs` | plik lub adres RTSP + `JobConfig`, zwraca `job_id` |
| GET | `/jobs/{id}` | status: `queued`, `running`, `review`, `published`, `rejected`, `error` + postęp 0–100 |
| GET | `/jobs/{id}/detections` | lista `Detection` |
| PATCH | `/jobs/{id}/detections/{det_id}` | zmiana `status`/`bbox` (korekta redaktora) |
| POST | `/jobs/{id}/detections` | dodanie maski ręcznej (`status: manual`) |
| POST | `/jobs/{id}/approve` | zatwierdzenie i publikacja |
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