# AGENTS.md – System automatycznej anonimizacji audio-wideo (ReportersWatch)

> Plik dla agenta w Cursorze. Trzymaj go krótkim: jest doczytywany przy każdej sesji.
> Szczegóły kontraktów: `CONTRACTS.md`. Plan tygodniowy: `PLAN.md`.

## Cel
Pipeline w Pythonie, który z plików (MP4/MOV, MP3) i strumienia RTSP usuwa twarze, tablice, tekst w kadrze,
wypowiadane dane osobowe i głos. Pseudonimizacja jest **odwracalna**, a redaktor przegląda wynik przed publikacją.

## Twarde wymagania (nie łam ich bez pytania)
- Wejście: MP4/MOV (H.264/H.265), MP3; ≤ 30 min; 720p–4K; języki pl/en. Inne materiały odrzucamy z komunikatem po polsku.
- RTSP jest wejściem i wyjściem; opóźnienie ≤ 15 s.
- Cele skuteczności: twarze 97%, tablice 95%, tekst 95%, WER ≤ 10%.
- Dane szyfrowane lokalnie AES-256 (GCM). Logowanie z 2FA (TOTP). Każde odzyskanie oryginału trafia do logu audytowego.
- Wyjątek od anonimizacji dotyczy tylko reportera (rozpoznawanego po zdjęciach); bez zdjęć anonimizujemy wszystkich.
- Retencja 5–30 dni od zakończenia przetwarzania (oryginały, wyniki, pliki tymczasowe).
- GUI po polsku, WCAG 2.1 AA.

## Architektura (moduły = osobne pakiety w `src/`)
```
src/
  core/        pipeline, walidacja, kolejka zadań, konfiguracja      (A)
  vision/      detekcja twarzy/tablic/tekstu, tracking, maskowanie   (A)
  stream/      RTSP in/out, przetwarzanie fragmentami                (A)
  audio/       ASR, wykrywanie danych osobowych, wyciszanie, zmiana głosu (B)
  security/    AES-256-GCM, magazyn zaszyfrowany, 2FA, log audytowy  (B)
  api/ + gui/  FastAPI, strony po polsku, raporty, retencja          (C)
tests/  data/samples/  docs/
```
Moduły komunikują się **wyłącznie** przez typy i funkcje z `CONTRACTS.md`. Zmiana kontraktu wymaga
uzgodnienia z zespołem. Nie importuj wnętrzności cudzego modułu.

## Profile sprzętowe (ważne)
Kod powstaje na słabych laptopach bez GPU, testy i demo idą na RTX 3060 Ti (8 GB VRAM).
- Profil wybiera zmienna `APP_PROFILE=dev|gpu` (plik `config/profiles.yaml`).
- `dev`: CPU, małe modele (np. Whisper tiny/base, lekki detektor), ograniczone próbki (≤ 30 s, 720p).
- `gpu`: CUDA/ONNX Runtime, większe modele, pełne rozdzielczości.
- Nigdy nie zakładaj GPU w kodzie. Urządzenie czytaj z konfiguracji i miej fallback na CPU.
- 8 GB VRAM jest mało: modele wideo i audio uruchamiaj sekwencyjnie lub w osobnych procesach, nie ładuj wszystkiego naraz.
  Detekcję rób na przeskalowanym obrazie (np. ~1080p), a maskę nakładaj na pełnej rozdzielczości. Dekodowanie i kodowanie
  przez FFmpeg (NVDEC/NVENC w profilu `gpu`).
- Przy każdej nowej wolnej operacji dodaj pomiar czasu (log `perf`), żeby benchmarki w tyg. 6–7 nie były niespodzianką.

## Konwencje
- Python 3.11 lub nowszy (sprawdzone na 3.13), typy (`mypy` czysty), `ruff`, `pytest`. Każda funkcja publiczna ma test na próbce z `data/samples/`.
- Modele ML ładuj leniwie i jednokrotnie. Ścieżki i progi bierz z konfiguracji, bez magicznych liczb w kodzie.
- Żadnych danych osobowych ani surowych oryginałów w logach. Klucze i poświadczenia nie trafiają do repo.
- Każdą zależność, model i zbiór wpisuj do `docs/decyzje.md` z licencją; GPL/AGPL/NC są dozwolone w projekcie akademickim.
- Komunikaty dla użytkownika po polsku, kod i komentarze po angielsku lub polsku, ale spójnie.

## Definicja „gotowe" dla zadania
1. Działa na próbce w profilu `dev`. 2. Test przechodzi. 3. Zgodne z `CONTRACTS.md`. 4. Wpis w `docs/decyzje.md`, jeśli wybrano bibliotekę lub model.
5. Krótki opis postępu (jedna fraza) do raportu tygodniowego.

## Który model w Cursorze do czego
**Mocny (Sonnet 5.5; Opus 5.5 tylko w trudnych momentach):** architektura i zmiany kontraktów, szkielet pipeline, integracja modułów,
tracking i odbicia, wyjątek reportera, RTSP i opóźnienie, przegląd bezpieczeństwa (AES/2FA/odzyskiwanie), debugowanie błędów międzymodułowych,
analiza benchmarków.
**Tani (Haiku 5.5 lub mały model Cursora):** testy jednostkowe, docstringi/README, regex i parsowanie, eksport CSV, boilerplate FastAPI,
lint i formatowanie, zmiany nazw, skrypty pomiarowe, komunikaty commitów.

Praca w oszczędnym trybie:
- Zadania nietrywialne: najpierw plan mocnym modelem (tryb Plan), potem wykonanie krok po kroku tańszym.
- Jeden czat = jedno zadanie. Po zamknięciu zadania zaczynaj nowy czat.
- Wskazuj pliki przez `@plik` zamiast kazać agentowi przeszukiwać repo.
- Wklejaj do czatu tylko fragment błędu (ostatnie ~30 linii), nie całe logi.

## Dziennik projektu (`STATUS.md`) – obowiązkowy
Plik `STATUS.md` w głównym katalogu repo to jedyne miejsce, z którego człowiek (lub inny asystent) ma się dowiedzieć, na czym stoi projekt.
Aktualizuj go **po każdym zamkniętym zadaniu** oraz **za każdym razem, gdy coś nie działa albo odbiega od `PLAN.md`/`CONTRACTS.md`**,
bez czekania na prośbę. Zasady:
- Sekcje już istnieją w szablonie. Uzupełniaj je, nie przebudowuj. „Stan bieżący" nadpisuj, a „Dziennik" tylko dopisuj na górze (najnowsze wpisy pierwsze).
- Wpis ma datę, krótki opis, listę zmienionych plików i wynik testów (przeszły/nie). Bez wklejania długich logów: najwyżej ostatnie ~10 linii błędu.
- Każde odstępstwo oznacz tagiem **[ODSTĘPSTWO]**: co miało być wg planu/kontraktu, co jest naprawdę i dlaczego.
- Każdy problem oznacz **[PROBLEM]**: objaw, co już sprawdzono, hipoteza przyczyny, status (otwarty/rozwiązany). Nie ukrywaj tego, co nie działa,
  i nie opisuj niedokończonej rzeczy jako gotowej.
- Zmianę kontraktu zapisz w sekcji „Zmiany kontraktów" (wersja, co, dlaczego, kogo to dotyka: B/C).
- Wyniki pomiarów (czas, VRAM, skuteczność, WER) wpisuj liczbami, z informacją o profilu (`dev`/`gpu`) i próbce.
- Bez danych osobowych, kluczy i haseł. Na końcu każdej sesji zaktualizuj „Następne kroki" i „Fraza do raportu tygodniowego".
- Na prośbę „zrób podsumowanie stanu" sprawdź `STATUS.md` względem faktycznego repo (`git status`, testy) i popraw rozbieżności.

## Zasady dla agenta
- Przed większą zmianą napisz krótki plan i poczekaj na zgodę.
- Nie zmieniaj kontraktów, wymagań ani wersji zależności bez pytania.
- Jeśli wymaganie jest niejasne, zapytaj, zamiast zgadywać (źródło prawdy: dokumentacja IO i notatki klienta).
- Nie dodawaj funkcji spoza bieżącego tygodnia z `PLAN.md`.
- `README.md` aktualizuj, gdy zmienia się instalacja, uruchomienie, skrypty lub zależności. Komendy w README muszą być sprawdzone: jeśli ich nie uruchomiłeś, oznacz je w README jako niesprawdzone i zapisz to w `STATUS.md`.


## Tryb stabilizacji
Obowiązuje do odwołania (kontrakty v0.3).
- Praca na gałęzi `fix/stabilizacja` (tag startowy `tydzien-2-przed-naprawa`).
- [PROBLEM] zamykasz dopiero z dowodem: nazwa testu, który przechodzi, oraz wpis w dzienniku `STATUS.md`. Bez dowodu zostaje otwarty.
- Moduły importują typy z `core` (`core.types.Detection`, `core.config.JobConfig`, `core.errors.ValidationError`). Zakaz własnych kopii i „atrap typów".
- Pipeline nie może zakończyć się „sukcesem" po cichu, gdy detektor lub moduł jest atrapą: wynik zawsze ma `warnings` (np. `plates_inactive`, `audio_stub`, `video_stub`).
- PowerShell 5.1: bez `&&` (osobne polecenia albo `;`).
