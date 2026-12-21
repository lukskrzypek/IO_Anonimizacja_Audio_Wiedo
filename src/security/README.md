# Moduł `security`

Szyfrowanie AES-256-GCM, zaszyfrowany lokalny magazyn mapowań, użytkownicy z hasłem + TOTP (2FA),
sesje, autoryzacja odzyskiwania oryginałów (rola `authorized` + ponowne 2FA) i log audytowy.
Zgodny z CONTRACTS v0.4 (sekcja 5 i 9 a-c). Funkcje `rotate_master_key`, `export_backup`,
`import_backup` i `delete_mappings` są **propozycjami zmiany kontraktu** (czekają na zgodę A).

## Użycie

```python
import security as sec

sec.configure("/ścieżka/do/danych", passphrase=None)  # hasło z ANON_MASTER_PASSPHRASE, jeśli None
secret = sec.create_user("redaktor1", "silne-haslo")  # rola domyślnie "editor"; secret -> QR
session = sec.authenticate("redaktor1", "silne-haslo", "123456")  # kod z aplikacji TOTP
sec.get_session(session.token)  # rola zawsze z bazy
sec.authorize_restore(session, "job_0123456789ab", "654321")  # rola authorized + NOWY kod TOTP
sec.logout(session.token)
sec.rotate_master_key("stare-haslo-glowne", "nowe-haslo-glowne")  # patrz: Rotacja
sec.delete_mappings("job_0123456789ab")  # patrz: Usuwanie mapowań
```

Katalog: argument `configure()` albo `ANON_SECURITY_DIR`. Dysk: `security.db` (SQLite), `master.salt`,
`master.check`, `audit.anchor` oraz `rotation.lock` (blokada). Chwilowo, w trakcie rotacji lub
kopii, pojawiają się katalogi `rotation.new`, `rotation.bak`, `rotation.done`, `backup.tmp-*`;
po poprawnym zakończeniu (także po błędzie) ich nie ma. Konta zakłada się tylko skryptem
`scripts/create_user.py`.

**Hasło główne:** tekst 1-1024 znaków, normalizowany do NFC (te same reguły przy `configure()` i
w `rotate_master_key`). Moduł nie narzuca minimalnej długości ponad „niepuste”; wymaganie siły hasła
to decyzja organizacyjna (zalecane długie zdanie, kilkanaście znaków i więcej). Hasła zapisane przed
wprowadzeniem NFC otwierają się dalej (próba w formie NFC, potem dokładnie tak, jak podano).

### Błędy (`exc.code` dla GUI/API)

| Wyjątek | `code` | Kiedy |
|---|---|---|
| `AuthenticationError` | `invalid_credentials` | logowanie nieudane (zawsze ten sam komunikat) |
| `AuthenticationError` | `totp_wait_next_code` | `authorize_restore`: kod z tego samego okna 30 s był już użyty; poproś o następny |
| `AuthenticationError` | `totp_invalid`, `account_locked` | `authorize_restore`: zły kod / konto zablokowane |
| `AuthenticationError` | `wrong_master_passphrase` | `rotate_master_key`: błędne stare hasło główne |
| `ConfigError` | `passphrase_invalid`, `rotation_in_progress`, `config_stale` | hasło poza regułami; trwa rotacja w innym procesie; stan w pamięci nieaktualny |
| `SecurityError` | `rotation_failed`, `audit_chain_invalid` | rotacja wycofana po błędzie dysku/bazy; log audytu uszkodzony |
| `SecurityError` | `backup_*` | patrz sekcja Kopia zapasowa |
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

## Rotacja hasła głównego (`rotate_master_key`)

`rotate_master_key(stare, nowe)` zmienia hasło główne bez utraty danych. Zmiana klucza głównego
zmienia wszystkie podklucze, więc rotacja przepisuje: mapowania (nowa sól, nowe nonce), sekrety TOTP,
log audytowy (łańcuch HMAC i kotwica liczone od nowa, wpis `master_rotated`) oraz `master.salt` i
`master.check`.

- **Przebieg:** (1) sprawdzenie starego hasła, błędne = `AuthenticationError`, na dysku nic się nie
  zmienia i nie ma wpisu audytu; (2) budowa nowego magazynu w `rotation.new/`; (3) weryfikacja
  publicznymi ścieżkami (każde mapowanie odszyfrowane nowym kluczem i porównane skrótem SHA-256 z
  oryginałem, sekrety TOTP, `verify_audit_chain`); (4) kopia starych plików w `rotation.bak/`,
  podmiana plików `os.replace`, zatwierdzenie zmianą nazwy `rotation.bak` na `rotation.done`.
- **Błąd w dowolnym punkcie** = stan jak przed rotacją: stare hasło działa, nic nie zginęło, nie
  ma plików tymczasowych. Jeśli proces zginie w trakcie podmiany, `configure()` przy następnym
  starcie wycofuje niezatwierdzoną rotację (przywraca pliki z `rotation.bak`).
- **Skutki:** wszystkie sesje są unieważnione (użytkownicy logują się ponownie). Pseudonimy
  użytkowników w logu przeliczane są tylko dla loginów istniejących w `users`; pseudonimy kont
  usuniętych zostają w starej postaci. Rotacja odmawia pracy (`audit_chain_invalid`), gdy łańcuch
  audytu jest uszkodzony, żeby nie zalegalizować manipulacji.
- **Wymagania:** wolne miejsce około 2-3x rozmiar magazynu; **inne procesy używające tego katalogu
  trzeba zatrzymać** (blokada `guard` działa tylko w obrębie jednego procesu, `rotation.lock`
  chroni tylko `configure()` i rotację). W obrębie procesu równoległe odczyty i zapisy czekają na
  koniec rotacji i nigdy nie widzą stanu pośredniego.
- **Czego rotacja nie robi:** nie zmienia starych kopii zapasowych. Otwierają się one starym
  hasłem głównym, więc po wycieku hasła trzeba też zniszczyć lub przeszyfrować stare kopie.

## Kopia zapasowa (`export_backup`, `import_backup`)

```python
sec.export_backup("D:/kopie/magazyn.bak", "haslo-kopii")  # moduł skonfigurowany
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

## Usuwanie mapowań (`delete_mappings`)

`delete_mappings(job_id) -> int` usuwa wszystkie mapowania zadania i zwraca ich liczbę
(idempotentne: kolejne wywołanie zwraca 0). `job_id` musi mieć format `job_` + 12 znaków hex,
inaczej `ValueError`. Usunięcie i wpis audytu `mappings_deleted` (tylko `job_id` i liczba) są jedną
transakcją. `secure_delete` zeruje strony bazy po usuniętych blobach. Inne zadania nie są ruszane.

Granice: funkcja jest wewnętrzna i **nie sprawdza roli** (jak `load_mapping`); decyzja o
retencji należy do core. Usunięcie nie obejmuje **kopii zapasowych** zrobionych wcześniej, więc
polityka retencji musi uwzględniać także je. Ślady poza plikiem bazy (dziennik systemu plików,
SSD) są poza kontrolą modułu.

## Model zagrożeń

Poniżej tylko to, co kod rzeczywiście robi. Testy poszczególnych zagrożeń:
`docs/testy_bezpieczenstwa.md`.

1. **Kradzież dysku lub laptopa** (chronione). Magazyn, sekrety TOTP i klucze pochodne są
   szyfrowane kluczem z hasła głównego; klucz główny nie trafia na dysk. Siła zależy od hasła
   głównego: scrypt (N=2^15) tylko spowalnia zgadywanie offline, a hasło główne nie ma blokady
   prób ani minimalnej długości. Jawne na dysku są: sól, nagłówki, hasze haseł użytkowników
   (scrypt z własną solą), pseudonimy w logu, `job_id` i `det_id`.
2. **Podmiana lub edycja danych na dysku** (wykrywane przy znajomości klucza). GCM wykrywa zmianę
   bloba, AAD wiąże blob z `job_id`+`det_id`. Edycję, usunięcie wpisu i obcięcie logu wykrywa
   `verify_audit_chain()`, jeśli atakujący nie zna hasła głównego. **Granice:** kto zna hasło
   główne (lub ma klucz w pamięci procesu), przebuduje log i kotwicę. Obcięcie końca logu razem z
   przywróceniem starej, poprawnej kotwicy nie jest wykrywane (kotwica leży na tym samym dysku;
   potrzebna kopia kotwicy poza maszyną, moduł jej nie robi). `verify_audit_chain()` trzeba
   wywoływać; moduł nie robi tego sam.
3. **Zgadywanie i przechwycenie logowania** (utrudnione). Hasło tylko jako hash z solą, TOTP w oknie
   ±1 krok i jednorazowy, blokada z wykładniczym czasem, jednolity błąd i czas odpowiedzi. Nie
   chroni przed przejęciem działającej sesji (token) ani kodem TOTP użytym przez napastnika przed
   właścicielem w tym samym kroku.
4. **Nadużycie uprawnień** (częściowo). `authorize_restore` wymaga roli z bazy i świeżego kodu;
   każda próba, także odmowa, trafia do logu. Same funkcje `load_mapping`, `save_mapping` i
   `delete_mappings` **nie sprawdzają roli**: każdy kod w procesie z odblokowanym kluczem ma do nich
   dostęp. Egzekwowanie zgody przed `load_mapping` to zadanie core.
5. **Kopia zapasowa** (chroniona hasłem kopii). Plik kopii jest w całości zaszyfrowany
   (AES-256-GCM, bloki 4 MiB), nie zawiera jawnych kluczy. Kto ma plik kopii i jej hasło, ma
   wszystkie dane użytkowników i log, ale mapowania nadal chroni hasło główne.
6. **Windows (uprawnienia plików).** Tryby 0600 i 0700 są tam ignorowane, a testy uprawnień
   pomijane. Ochronę zapewniają wyłącznie uprawnienia NTFS katalogu danych i kopii (katalog w
   profilu użytkownika, bez udziału innych kont; zalecane BitLocker). Blokada między procesami
   (`msvcrt`) i twarde dowiązania w rotacji działają na NTFS (testy rotacji przeszły na Windows).
   Antywirus może chwilowo trzymać nowy plik i przerwać rotację (wtedy stan zostaje jak
   przed nią).
7. **Poza zakresem:** złośliwe oprogramowanie na maszynie z odblokowanym kluczem, keylogger,
   zrzut pamięci procesu, zdalny dostęp i sieć, dwa procesy piszące do jednego katalogu podczas
   rotacji, starsze bazy z logiem sprzed HMAC (nie przejdą weryfikacji).

### Znane luki (propozycje w `docs/testy_bezpieczenstwa.md`, decyduje A)

Końcowy `\n` w identyfikatorach (L-1), `TypeError` przy nie-tekstowych identyfikatorach (L-2),
sesja przeżywa usunięcie i ponowne założenie konta (L-3), brak zewnętrznej kopii kotwicy (L-4),
brak limitu rozmiaru bloba (L-5), `configure()` ujawnia ścieżkę przy błędzie systemu plików (L-6),
loginy rozróżniają wielkość liter (U-1).

## Procedura awaryjna

- **Utrata hasła głównego = brak odzysku.** Mapowania są zaszyfrowane kluczem z tego hasła; nie ma
  klucza zapasowego, resetu ani ominięcia. Kopia zapasowa nie pomaga (po imporcie też potrzebne
  jest hasło główne). Dlatego hasło główne trzymaj w sejfie lub zapieczętowanej kopercie u dwóch
  osób. Jeśli proces z odblokowanym kluczem jeszcze działa, można nim odczytać potrzebne
  oryginały (`load_mapping`) zanim go zamkniesz, ale ani rotacja, ani kopia nie ominą braku hasła.
- **Utrata hasła kopii** = kopia bezużyteczna (GCM nie ma obejścia). Zrób nową kopię.
- **Podejrzenie wycieku hasła głównego:** `rotate_master_key`, potem zniszczenie lub
  przeszyfrowanie starych kopii (otwierają się starym hasłem) i ponowne zalogowanie wszystkich.
- **Przerwana rotacja** (awaria zasilania): wystarczy uruchomić `configure()` ze starym hasłem;
  niezatwierdzona rotacja jest wycofywana automatycznie. Rotację można powtórzyć.
- **Zgubiony telefon z TOTP lub hasło użytkownika:** moduł nie ma resetu. Zakłada się nowe konto
  skryptem `scripts/create_user.py`; usunięcie starego wymaga ingerencji administratora w bazę
  (patrz L-3: do czasu naprawy po takiej ingerencji unieważnij sesje przez rotację klucza).
- **Uszkodzony log audytu** (`verify_audit_chain()` zwraca `False`): potraktuj jako incydent,
  zachowaj kopię katalogu do analizy, nie rotuj klucza (rotacja odmówi pracy).
