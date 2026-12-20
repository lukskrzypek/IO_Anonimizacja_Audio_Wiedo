# Scenariusz pokazu (beta, tydzień 4)

Pokaz z poziomu GUI na nagraniach prowadzącego (`data/samples/video1.*`, `video2.*`, język
angielski) oraz na krótkim fragmencie przetwarzanym na żywo. Profil: `dev` (CPU).
Nagrania, klatki i transkrypty zostają poza repo. Ten dokument nie zawiera treści wypowiedzi
ani danych osobowych.

Pełne przetworzenie na tym laptopie (profil `dev`, zakres `face,txt,audio`, język `en`,
pomiar 2026-12-19, `docs/pomiary/`):

| Nagranie | Długość kontenera | Czas przetwarzania | Współczynnik |
|---|---|---|---|
| video1 | ok. 129 s (obraz ok. 41 s) | 1709 s (ok. 28 min) | 13,3× |
| video2 | ok. 139 s | 4621 s (ok. 77 min) | 33,3× |

Oba czasy są dłuższe niż ok. 3× długość nagrania. Kafelkowanie w profilu `dev` jest już
wyłączone (`face_tiles` i `plate_tiles`: `enabled: false` w `config/profiles.yaml`), więc
wyłączenie kafelków nic tu nie przyspieszy. Propozycja na pokaz (bez zmiany konfiguracji,
dopóki nie będzie zgody):

1. Na żywo tylko krótki fragment (ok. 10 s) z zakresem **tylko audio**.
2. Podgląd, korekta i zatwierdzenie na zadaniach zapasowych z nocy (`scripts/precompute_demo.py`).
3. Gdyby i fragment był za długi: jeszcze krótszy wycinek `ffmpeg -t`.

Nie uruchamiaj pełnego video1/video2 na żywo podczas pokazu.

## Przygotowanie (dzień wcześniej)

W katalogu repozytorium, aktywny `.venv`:

```powershell
python scripts/prepare_demo.py
```

Skrypt sprawdza nagrania, zakłada konta `editor` i `authorized` w `data/demo-runtime/security/`,
wycina 10 s z video2 do `data/demo-runtime/live/live_10s.mp4` (poza repo), uruchamia `scripts/doctor.py`
i wypisuje zmienne katalogów oraz komendę serwera. Hasła kont, sekrety 2FA, URI `otpauth://`
i hasło główne **nie** pojawiają się w konsoli.
Ponowne uruchomienie nie nadpisuje kont. Nowe hasła: `python scripts/prepare_demo.py --force`
(czyści magazyn demo; zadania w `data/demo-runtime/jobs/` zostają, ale mapowania trzeba policzyć od nowa).

Pliki z hasłem i sekretami (poza repo, nie wysyłaj poza ten komputer, także jako kopia zapasowa
na mail, pendrive współdzielony czy chmurę):

- `data/demo-runtime/security/demo_credentials.json` — hasło główne, hasła kont, sekrety TOTP
- `data/demo-runtime/set_env.ps1` — zmienne sesji, w tym hasło główne do automatyzacji
- magazyn `data/demo-runtime/security/` (`security.db` i pliki klucza)

Na Windowsie `chmod 0600` nie ogranicza ACL; ochronę dają uprawnienia NTFS profilu użytkownika.
Kopia zapasowa tych plików zostaje na tym samym komputerze.

Wpisz sekrety 2FA do aplikacji na telefonie **oraz** na komputerze (zapas, gdy telefon padnie).
Odczytaj je lokalnie z `demo_credentials.json`. Nie commituj tego pliku i nie wklejaj sekretów
do `STATUS.md`.

Na noc (ok. 1,5–2 h na CPU, można przerwać i wznowić):

```powershell
python scripts/precompute_demo.py
```

Bez `--input` skrypt bierze `video1` i `video2`. Log: `data/demo-runtime/logs/precompute.log`.
Indeks zadań: `data/demo-runtime/demo_jobs.json`.
`--fresh` wysyła nagrania od zera, bez korzystania z wcześniejszych zadań zapasowych.

`--data-dir` wskazuje **korzeń** pokazu albo próby (domyślnie `data/demo-runtime`). W korzeniu
leżą rodzeństwem: `jobs/` (`ANON_DATA_DIR`), `security/` (`ANON_SECURITY_DIR`, tu też
`demo_credentials.json`), `logs/`, `live/`, `set_env.ps1`, `demo_jobs.json`. Magazyn
bezpieczeństwa nie może leżeć w katalogu zadań, stąd rodzeństwo. Doctor przechodzi bez BRAK
dla obu korzeni.

Próba na krótkim pliku, bez ruszania katalogu pokazu:

```powershell
python scripts/prepare_demo.py --data-dir data/demo-test
python scripts/precompute_demo.py --data-dir data/demo-test --input data\demo-runtime\live\live_10s.mp4 --dry-run
python scripts/precompute_demo.py --data-dir data/demo-test --input data\demo-runtime\live\live_10s.mp4
```

`--dry-run` wypisuje pliki do wysłania, ścieżkę logu, ścieżkę pliku z hasłem (bez hasła)
i czy ten plik jest ignorowany przez git. `data/demo-test/` jest w `.gitignore`. Konta i hasła
próby są w `data/demo-test/security/`.
Przed próbą: `python scripts/demo_check.py --data-dir data/demo-test`.

Rano, przed pokazem:

```powershell
python scripts/demo_check.py
```

(dla próby: `--data-dir data/demo-test`). Oczekiwane: `0 BRAK`. Port 8000 musi być wolny.

## Start serwera

Ustaw katalogi (linie z `prepare_demo.py` albo `. data\demo-runtime\set_env.ps1`).
Na prawdziwych danych serwer startuje **bez** `--no-prompt`: hasło główne wpisujesz przez `getpass`.

```powershell
python scripts/run_server.py
```

`--no-prompt` zostaje dla automatyzacji (`precompute_demo.py` w nocy), gdy hasło jest w środowisku
procesu, nie w konsoli pokazu.

GUI: [http://127.0.0.1:8000/](http://127.0.0.1:8000/).

## Scenariusz krok po kroku

Poniżej: co kliknąć, co powiedzieć, czego się spodziewać. Etykiety są z obecnego GUI
(`src/gui/i18n_pl.json`).

### 1. Logowanie z 2FA

- **Zrób:** login `editor`, hasło z przygotowania, 6-cyfrowy kod z aplikacji.
- **Powiedz:** „Wejście wymaga hasła i drugiego składnika. Kod zmienia się co 30 sekund.
  Zegar komputera musi być zsynchronizowany.”
- **Spodziewaj się:** ekran „Ustawienia zadania”, w pasku „Zalogowano jako: editor (editor)”.
  Zły kod: „Nie udało się zalogować.” Ten sam kod dwa razy: komunikat, żeby poczekać na kolejny.

Konto `authorized` jest do odzyskania oryginału (przycisk na dole). Na pokazie bety wystarczy
wspomnieć, że odzyskanie wymaga roli i **nowego** kodu 2FA.

### 2. Przetwarzanie na żywo (początek pokazu)

Krótki fragment, zakres tylko audio — kilkadziesiąt sekund, nie półtorej godziny.

Jeśli klipu nie ma:

```powershell
ffmpeg -y -ss 0 -t 10 -i data\samples\video2.mp4 -c:v libx264 -preset veryfast -c:a aac data\demo-runtime\live\live_10s.mp4
```

Kopia zostaje poza repo (`data/demo-runtime/live/`).

- **Zrób:** „Plik wideo lub audio” → `data/demo-runtime/live/live_10s.mp4`.
  Odznacz „Twarze i tablice (Face)” i „Tekst na ekranie (TXT)”. Zostaw „Mowa i głos (Audio)”.
  Język materiału: **angielski**. Retencja może zostać 14. „Anonimizuj”.
- **Powiedz:** „Na żywo puszczamy 10 sekund z zakresem mowy. Pełne nagrania na tym laptopie
  trwają ok. 28 i 77 minut, więc ich wynik przygotowaliśmy wcześniej.”
- **Spodziewaj się:** status „W kolejce”, potem „Przetwarzanie materiału” z procentem etapów
  (skoki, nie płynny pasek). Pomiar CLI na tym komputerze (2026-12-19, profil `dev`, klip 10 s
  z video2, zakres tylko `audio`, język `en`): **3 s**, wynik 2 781 873 B, ostrzeżeń brak.
  Przez GUI dolicz start procesu roboczego. „Gotowe do weryfikacji”. Lista wykryć może być
  pusta albo mieć „Dane w mowie” — detektor PII na tych nagraniach łapie mało (patrz
  ograniczenia). Wynik tego zadania sprawdzamy na końcu pokazu (krok 10).

### 3. Wybór pliku i konfiguracja (gdyby pokazywać pełne nagranie)

Tylko gdy czas pozwala albo jest wynik zapasowy i chodzi o sam formularz, bez czekania.

- **Zrób:** wybierz `video1` albo `video2`. Zostaw Face, TXT i Audio. Język: **angielski**.
- **Powiedz:** „Nagrania prowadzącego są po angielsku; język ASR trzeba ustawić ręcznie.
  Face obejmuje twarze i tablice.”
- **Spodziewaj się:** nazwa i rozmiar pliku pod polem. Pusty zakres albo zły format: komunikat
  po polsku, zadanie nie startuje.

### 4. Uruchomienie i postęp

- **Zrób:** „Anonimizuj”. Nie zamykaj karty.
- **Powiedz:** „Jedno zadanie naraz. Kolejne czekałoby w kolejce. Modele ładują się w procesie
  roboczym, serwer zostaje odpowiadający.”
- **Spodziewaj się:** procent 0 → etapy → 100 i „Gotowe do weryfikacji”. Przy atrapie albo
  braku wag pojawi się blok ostrzeżeń (np. tablice albo tekst nieaktywne). Na pomiarze
  2026-12-19 na tych nagraniach ostrzeżeń nie było.

Pełne video1/video2 na żywo: ok. 28 min i ok. 77 min. Na pokazie korzystaj z zadań zapasowych.

### 5. Zadania zapasowe (podgląd, korekta, zatwierdzenie)

Po nocnym `precompute_demo.py` w `data/demo-runtime/jobs/jobs/` są zadania w stanie `review`.
Identyfikatory są w `data/demo-runtime/demo_jobs.json`.

**Stan GUI na dziś:** po zalogowaniu ekran nie pokazuje listy wcześniejszych zadań i nie
wczytuje `job_id`. Podgląd to siatka z ramkami, bez odtwarzacza wyniku (`preview-link`).
Nie ma przycisku „Zastosuj zmiany” (`POST /render`). Oś czasu jest na stałe 60 s.
Dopóki GUI tego nie dowiezie, pełny przegląd zapasowy z samego GUI nie przejdzie.
Obejście na pokaz: konsola API (poniżej) albo nagranie ekranu z `smoke_api` / wcześniejszego
przebiegu. Nie opisuj tego jako działającego GUI.

Gdy GUI nadal nie otwiera starego zadania, a trzeba pokazać API:

1. Zaloguj się (token zostaje w pamięci karty; do konsoli wklejasz go tylko lokalnie).
2. `GET /jobs/{id}` — `review`, `preview_stale`.
3. `GET /jobs/{id}/detections` i `GET /jobs/{id}/report`.
4. `POST /jobs/{id}/preview-link`, potem otwórz zwrócony `/preview/...`.
5. Po korekcie: `POST /jobs/{id}/render`, czekaj na `review` i `preview_stale=false`.
6. `POST /jobs/{id}/approve`.

### 6. Podgląd

- **Zrób (GUI dziś):** lista „Wykryte elementy”, zakładka „Do sprawdzenia”, kliknięcie pozycji
  ustawia czas i podświetla ramkę na siatce.
- **Powiedz:** „Redaktor widzi typ, czas, pewność i status. Docelowy podgląd to odtworzenie
  pliku wynikowego; API już serwuje `/preview/{token}` z Range.”
- **Spodziewaj się:** ramki twarzy/tablic/tekstu na siatce; audio bez ramki. Oś czasu GUI
  kończy się na 60 s, więc dalsze wykrycia video1/video2 na znacznikach będą ściśnięte.
  To ograniczenie obecnego GUI, nie pipeline.

### 7. Odrzucenie fałszywego trafienia

Na arkuszach kontrolnych detekcje tablic na materiale studyjnym bez tablic wyglądają na
fałszywe alarmy.

- **Zrób:** w zakładce „Do sprawdzenia” przy pozycji „Tablica rej.” kliknij „Odrzuć”.
- **Powiedz:** „Fałszywe trafienie redaktor odrzuca. Maska z tej detekcji nie powinna zostać
  w wyniku po ponownym nałożeniu.”
- **Spodziewaj się:** status „odrzucone”, pozycja znika z listy oczekujących. W API
  `preview_stale` staje się `true`. Obecne GUI nie pokazuje banera o nieaktualnym podglądzie.

### 8. Dodanie maski

- **Zrób:** „+ Dodaj maskę ręcznie”.
- **Powiedz:** „Gdy detektor pominie twarz, redaktor dokłada maskę. W obecnym GUI ramka jest
  wstawiana w stałym miejscu i na 4 sekundy od bieżącego czasu osi — to atrapa rysowania,
  nie wybór myszą.”
- **Spodziewaj się:** komunikat „Dodano ręczną maskę.”, typ „Twarz”, status „ręczne”.

### 9. „Zastosuj zmiany”

Kontrakt i API: `POST /jobs/{id}/render` (202), worker nakłada maski ponownie na oryginał
(bez `rejected`), zadanie wraca do `review`, `preview_stale=false`.

- **Powiedz:** „Sama zmiana listy nie przemalowuje jeszcze pliku. Dopiero ponowne nałożenie
  masek aktualizuje wynik.”
- **Stan GUI na dziś:** przycisku „Zastosuj zmiany” nie ma. Na pokazie z obecnego GUI nie
  da się tego kliknąć. Albo wołasz render z API, albo mówisz wprost, że krok jest w API,
  a przycisk jest po stronie GUI tygodnia 4 (gałąź C / plan B).

### 10. Zatwierdzenie, raport, powrót do zadania na żywo

- **Zrób:** „Zatwierdź i opublikuj”. Potem spójrz na „Podsumowanie raportu pliku”
  (twarze, tablice, tekst, mowa, łącznie).
- **Powiedz:** „Publikacja kopiuje wynik do katalogu `published/`. Raport liczy detekcje,
  bez treści wypowiedzi.”
- **Spodziewaj się:** „Opublikowano” / „Materiał został zatwierdzony i opublikowany.”
  Raport z liczbami. Potem wróć do zadania z kroku 2 (10 s, tylko audio): status review,
  ewentualne wyciszenia, raport mowy.

„Odrzuć” na dole odrzuca cały materiał (status `rejected`), bez kasowania plików (retencja
jest w tygodniu 5).

## Co powiedzieć na koniec (ograniczenia)

Jeszcze nie zrobione albo świadomie słabe na becie:

- Skuteczność detektorów niezmierzona (brak oznaczenia wzorcowego). Na arkuszach: część twarzy
  w tle bez maski, napisy w belkach często nadal czytelne, fałszywe tablice na materiale
  studyjnym.
- video1: obraz ok. 41 s przy dźwięku ok. 129 s i błędy H.264; walidator tego nie odrzuca.
- Detektor danych w mowie jest regułowy; na video1 dał 0 zakresów, na video2 — 2, przy większej
  liczbie imion w transkrypcie.
- Brak RTSP (tydzień 6–7).
- Brak zmiany głosu (`modify` jest wyłączone; tydzień 5). Jest tylko wyciszenie.
- Brak śledzenia obiektów i wyjątku reportera (tydzień 5).
- GUI nie otwiera zadań po restarcie, nie odtwarza wyniku, nie ma „Zastosuj zmiany”.
- Czas CPU: 13× i 33× długość nagrania.

## Plan awaryjny

1. **Wynik zapasowy.** Zadania z `precompute_demo.py` w `review`. Jeśli GUI ich nie otworzy —
   pokaz przez API / podgląd `/preview/{token}` albo slajd z liczbami z `docs/nagrania_prowadzacego.md`.
2. **Krótki fragment.** Zamiast pełnego pliku: `ffmpeg -t 10` (albo krócej) i zakres tylko audio.
3. **Nagranie ekranu.** Wcześniej nagrany udany przebieg (logowanie → fragment na żywo →
   korekta na wyniku zapasowym → raport). Puszczasz nagranie, gdy model, port albo 2FA padnie
   na sali. Plik nagrania trzymaj poza repo.
4. **2FA.** Sekret także w aplikacji na laptopie. `demo_check.py` sprawdza zegar.
5. **Port zajęty.** Zamknij stary serwer; `demo_check.py` zgłosi BRAK z komendą.

## Komendy (skrót)

```powershell
python scripts/prepare_demo.py
python scripts/precompute_demo.py
python scripts/demo_check.py
python scripts/run_server.py
```

PowerShell 5.1: bez `&&` — osobne polecenia albo `;`.
