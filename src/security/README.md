# Moduł `security`

Szyfrowanie AES-256-GCM, zaszyfrowany lokalny magazyn mapowań, użytkownicy z hasłem + TOTP (2FA),
sesje, autoryzacja odzyskiwania oryginałów (rola `authorized` + ponowne 2FA) i log audytowy.
Zgodny z CONTRACTS v0.3 (sekcja 5 i 9 a–c).

## Użycie

```python
import security as sec

sec.configure("/ścieżka/do/danych", passphrase=None)  # hasło z ANON_MASTER_PASSPHRASE, jeśli None
secret = sec.create_user("redaktor1", "silne-haslo")  # rola domyślnie "editor"; secret -> QR
session = sec.authenticate("redaktor1", "silne-haslo", "123456")  # kod z aplikacji TOTP
sec.get_session(session.token)  # rola zawsze z bazy
sec.authorize_restore(session, "job_0123456789ab", "654321")  # rola authorized + NOWY kod TOTP
sec.logout(session.token)
```

Katalog: argument `configure()` albo `ANON_SECURITY_DIR`. Dysk: `security.db` (SQLite), `master.salt`,
`master.check`, `audit.anchor`. Konta zakłada się tylko skryptem `scripts/create_user.py`.

### Błędy (`exc.code` dla GUI/API)

| Wyjątek | `code` | Kiedy |
|---|---|---|
| `AuthenticationError` | `invalid_credentials` | logowanie nieudane (zawsze ten sam komunikat) |
| `AuthenticationError` | `totp_wait_next_code` | `authorize_restore`: kod z tego samego okna 30 s był już użyty; poproś o następny |
| `AuthenticationError` | `totp_invalid`, `account_locked` | `authorize_restore`: zły kod / konto zablokowane |
| `AuthorizationError` | `session_invalid`, `role_denied` | sesja nieznana, wygasła, wylogowana; brak roli `authorized` |

## Zachowanie

- **Sesje:** token losowy (256 bitów), w bazie tylko jego HMAC. Ważność 8 h. `get_session` czyta rolę z
  tabeli `users` przy każdym użyciu, więc zmiana roli lub usunięcie konta działa od razu; `logout` unieważnia.
  Obiekt `Session` przekazany do funkcji nie jest źródłem prawdy (liczy się `session.token`).
- **Kod TOTP:** dokładnie 6 cyfr ASCII, porównania na bytes; inne wejście to `AuthenticationError`.
  Okno ±1 krok (30 s). Każdy krok można zużyć raz (logowanie i restore dzielą licznik), dlatego restore
  zaraz po logowaniu wymaga kodu z następnego kroku (`totp_wait_next_code`).
- **`authenticate`** działa w jednej transakcji `BEGIN IMMEDIATE`: równoległe próby nie omijają blokady
  ani ochrony przed ponownym użyciem kodu. Efekt uboczny: scrypt (~0,1 s) liczy się pod blokadą zapisu,
  więc logowania są szeregowane.
- **Hasło:** NFC, 10–1024 znaków, scrypt (N=2^15). Czas odpowiedzi nie zależy od tego, czy login istnieje
  ani czy konto jest zablokowane (liczymy scrypt zawsze, dla nieistniejącego loginu na atrapie).
- **Blokada konta:** po 5 błędach 5 min, każda kolejna 2x dłuższa (limit 24 h); udane logowanie zeruje
  poziom. Próby w czasie blokady jej nie przedłużają. Blokada dotyczy też `authorize_restore`.
- **Log audytowy:** tylko dopisywanie (triggery), łańcuch HMAC z podkluczem HKDF, `job_id` = `job_` + 12 hex
  albo `None`. Obok `audit.anchor` (liczba wpisów + ostatni skrót, z własnym MAC). `verify_audit_chain()`
  wykrywa edycję, przeliczenie łańcucha bez klucza i obcięcie końca logu.
- **Zapis `master.salt`/`master.check`/`audit.anchor`:** atomowo (plik tymczasowy, `fsync`, `os.replace`).
- **Perf:** każdy scrypt loguje `perf stage=scrypt op=... seconds=...` (bez haseł i loginów).

## Kopia zapasowa (`export_backup`, `import_backup`)

```python
sec.export_backup("D:/kopie/magazyn.bak", "haslo-kopii")          # moduł skonfigurowany
sec.import_backup("D:/kopie/magazyn.bak", "haslo-kopii", "D:/nowy")  # cel: pusty katalog
```

- **Hasło kopii** (NFC, 1-1024 znaków) jest niezależne od hasła głównego. Po imporcie magazyn
  otwiera się **hasłem głównym źródłowego magazynu** (mapowania są zaszyfrowane jego kluczem).
- Eksport robi spójną migawkę (SQLite `backup`), bez sesji, pod blokadą modułu; plik nie może
  istnieć (kopia niczego nie nadpisuje) ani leżeć w katalogu danych. Dopisuje wpis audytu
  `backup_exported` (po migawce, więc nie ma go w tej kopii).
- Import nie wymaga `configure()`. Cel: pusty katalog (brak katalogu też jest poprawny; domyślnie
  `ANON_SECURITY_DIR`). Najpierw rozpakowanie i kontrola (`PRAGMA integrity_check`, komplet plików)
  w katalogu tymczasowym obok celu, potem podmiana. Błąd = cel bez zmian, bez plików tymczasowych.
- Kody błędów: `backup_invalid` (złe hasło albo uszkodzenie: GCM nie odróżnia), `backup_format`,
  `backup_unsafe_entry`, `backup_target_not_empty`, `backup_target_exists`, `backup_failed`.

### Format pliku kopii (wersja 1)

```
nagłówek, 30 B:  "ANONSBAK" (8) | wersja u16 = 1 | sól scrypt (16) | rozmiar bloku u32 = 4194304
bloki, do końca: długość u32 | nonce (12) | szyfrogram + tag GCM (16)
```

Liczby w porządku big-endian. Klucz = scrypt(hasło kopii, sól z nagłówka; N=2^15, r=8, p=1).
Każdy blok niesie dokładnie 4 MiB danych (ostatni 1-4 MiB), ma własny losowy nonce, a
`AAD = nagłówek | numer bloku u64 | znacznik ostatni u8`. Znacznika nie ma w pliku: czytelnik uznaje
blok za ostatni, gdy po nim kończy się plik. Zamiana kolejności, usunięcie końca, dopisanie bajtów
i zmiana nagłówka kończą się błędem (GCM albo struktury). Odczyt i zapis działają blok po bloku.

Po odszyfrowaniu bloki dają strumień: `nazwa_len u16 | nazwa ASCII | rozmiar u64 | dane`, powtarzany
dla wpisów, i `nazwa_len = 0` na końcu. Dozwolone nazwy: `security.db`, `audit.anchor`,
`master.salt`, `master.check` (każda najwyżej raz). Inne nazwy, w tym `..`, ścieżki bezwzględne i
separatory, odrzuca import (`backup_unsafe_entry`); kopia nie ma jak przenieść linku.
W kopii nie ma jawnych kluczy: klucza głównego nie ma na dysku, a `master.check` i dane są już
zaszyfrowane kluczem głównym. Poza tym cały strumień szyfruje klucz kopii.

Granice: kopia chroni siłą hasła kopii (scrypt); kto zna hasło kopii i główne, ma wszystko.
Podmiana celu między sprawdzeniem a zmianą nazwy katalogu jest teoretycznie możliwa dla innego
procesu z prawem zapisu w katalogu nadrzędnym.

## Model zagrożeń

1. **Kradzież dysku/laptopa** – magazyn, sekrety TOTP i klucze są szyfrowane; bez hasła głównego nic nie
   odczytasz. Siła zależy od hasła głównego (scrypt spowalnia zgadywanie). Klucz główny nie trafia na dysk.
2. **Podmiana lub edycja danych na dysku** – GCM wykrywa zmiany, AAD wiąże blob z `job_id`+`det_id`.
   Edycję i obcięcie logu wykrywa `verify_audit_chain()`, jeśli atakujący nie zna hasła głównego.
   **Granica:** kto zna hasło główne (lub ma klucz w pamięci procesu), może przebudować log i kotwicę;
   `audit.anchor` leży na tym samym dysku. Kopia kotwicy poza maszyną nie jest robiona przez moduł.
   Usunięcie wszystkich wpisów razem z kotwicą daje log „pusty, ale spójny".
3. **Zgadywanie i przechwycenie logowania** – hasło tylko jako hash z solą, TOTP ±1 krok i jednorazowy,
   blokada z wykładniczym czasem, jednolity błąd. Nie chroni przed przejęciem działającej sesji
   (token) ani kodu TOTP przechwyconego i użytego przed właścicielem w tym samym kroku.
4. **Nadużycie uprawnień** – `authorize_restore` wymaga roli z bazy i świeżego kodu; każda próba (także
   odmowa) trafia do logu. Moduł nie oddaje oryginału z sesji. Po zgodzie core woła `load_mapping`
   (wewnątrz `decrypt_blob`) w `core.restore_original`.
5. **Windows** – tryby 0600/0700 są tam ignorowane; ochronę zapewniają uprawnienia NTFS katalogu danych.
6. **Poza zakresem** – złośliwe oprogramowanie na maszynie z odblokowanym kluczem, keylogger, rotacja
   hasła głównego (brak; wymaga ponownego zaszyfrowania), zdalny dostęp i sieć, kasowanie mapowań pod
   retencję (FR-13, osobne zadanie), starsze bazy z logiem sprzed HMAC (nie przejdą weryfikacji).
