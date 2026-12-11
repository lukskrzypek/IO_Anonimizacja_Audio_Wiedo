# Moduł `security`

Szyfrowanie AES-256-GCM, zaszyfrowany lokalny magazyn mapowań, użytkownicy z hasłem + TOTP (2FA),
sesje, autoryzacja odzyskiwania oryginałów (rola `authorized` + ponowne 2FA) i log audytowy.
Zgodny z CONTRACTS v0.3 (sekcja 5 i 9 a–c).

## Użycie

```python
import security as sec

sec.configure("/ścieżka/do/danych", passphrase=None)   # hasło z ANON_MASTER_PASSPHRASE, jeśli None
secret = sec.create_user("redaktor1", "silne-haslo")                 # rola domyślnie "editor"; secret -> QR
session = sec.authenticate("redaktor1", "silne-haslo", "123456")     # kod z aplikacji TOTP
sec.get_session(session.token)                                       # rola zawsze z bazy
sec.authorize_restore(session, "job_0123456789ab", "654321")         # rola authorized + NOWY kod TOTP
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
   odmowa) trafia do logu. **Uwaga:** `recover_original` (starsza funkcja) sprawdza rolę i sesję, ale NIE
   wymaga ponownego 2FA; docelowo odzyskiwanie ma iść przez `authorize_restore` (A: `core.restore_original`).
5. **Windows** – tryby 0600/0700 są tam ignorowane; ochronę zapewniają uprawnienia NTFS katalogu danych.
6. **Poza zakresem** – złośliwe oprogramowanie na maszynie z odblokowanym kluczem, keylogger, rotacja
   hasła głównego (brak; wymaga ponownego zaszyfrowania), zdalny dostęp i sieć, kasowanie mapowań pod
   retencję (FR-13, osobne zadanie), starsze bazy z logiem sprzed HMAC (nie przejdą weryfikacji).
