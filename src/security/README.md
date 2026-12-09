# Moduł `security`

Szyfrowanie AES-256-GCM, zaszyfrowany lokalny magazyn mapowań, użytkownicy z hasłem + TOTP (2FA),
rola `authorized` do odzyskiwania oryginałów i log audytowy.

## Użycie

```python
import security as sec

sec.configure("/ścieżka/do/danych", passphrase=None)   # hasło z ANON_MASTER_PASSPHRASE, jeśli None
secret = sec.create_user("redaktor1", "silne-haslo", "editor")      # secret -> kod QR
session = sec.authenticate("redaktor1", "silne-haslo", "123456")    # kod z aplikacji TOTP
sec.save_mapping("job1", "det7", b"...")                            # pipeline
original = sec.recover_original(session_authorized, "job1", "det7") # rola + wpis w logu
```

Katalog: argument `configure()` albo `ANON_SECURITY_DIR`. Dysk: `security.db` (SQLite, 0600),
`master.salt`, `master.check`.

## Założenia (decyzje podjęte przy braku wytycznych)

- Kontrakt nie ma sesji w `load_mapping`, więc **dodano** `recover_original(session, job_id, det_id)`,
  która sprawdza rolę i zapisuje audyt. `load_mapping` jest dla pipeline'u (bez roli); kod
  odzyskujący oryginały dla człowieka musi wołać `recover_original`.
- Blob w magazynie jest dodatkowo szyfrowany kluczem magazynu (AAD = `job_id`+`det_id`).
- Klucz główny: scrypt z hasła głównego; podklucze (magazyn, TOTP, audyt, sesje) przez HKDF.
  Klucz nie trafia na dysk. Opcjonalne `argon2-cffi` nie jest użyte (scrypt wystarcza).
- Hasło min. 10 znaków. Po 5 błędach blokada konta na 5 minut. Sesja ważna 8 godzin.
- Login w logu to pseudonim (HMAC), szczegóły filtrowane (nazwy/wartości mogące zawierać dane
  osobowe są odrzucane lub zastępowane `<redacted>`).

## Model zagrożeń

1. **Kradzież dysku/laptopa** – magazyn, sekrety TOTP i klucze są szyfrowane; bez hasła głównego
   nic nie odczytasz. Siła zależy od hasła głównego (scrypt spowalnia zgadywanie).
2. **Podmiana lub edycja danych na dysku** – GCM wykrywa zmiany, AAD wiąże blob z `job_id`+`det_id`
   (zamiana wpisów kończy się błędem). Log ma triggery append-only i łańcuch skrótów
   (`verify_audit_chain()`); administrator z dostępem do pliku i hasła głównego może jednak przebudować
   cały log, więc na produkcji warto okresowo kopiować ostatni skrót poza maszynę.
3. **Zgadywanie i przechwycenie logowania** – hasło tylko jako hash z solą, TOTP z oknem ±1 krok,
   odrzucanie powtórzeń kodu, blokada po błędach, jednolity błąd (bez zdradzania, co było złe),
   porównania stałoczasowe.
4. **Nadużycie uprawnień** – odzyskać oryginał może tylko `authorized` z poprawnie podpisaną sesją;
   każda próba (udana, odmowa, błąd) trafia do logu. Zewnętrzny audyt logu nadal jest potrzebny.
5. **Poza zakresem** – złośliwe oprogramowanie na maszynie z odblokowanym kluczem w pamięci, atak
   na sam proces Pythona, przechwycenie hasła głównego (keylogger), bezpieczne przechowywanie i
   rotacja hasła głównego (brak: zmiana hasła wymaga ponownego zaszyfrowania danych), zdalny dostęp
   i sieć (moduł działa lokalnie).
