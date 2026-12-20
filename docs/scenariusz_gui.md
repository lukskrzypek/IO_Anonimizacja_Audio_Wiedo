# Scenariusz testu ręcznego GUI – Krok po kroku

Ten dokument służy do końcowego odbioru ręcznego interfejsu przed przeglądem.

## Przygotowanie
- Uruchomione API (lub mock) oraz serwowane GUI (`src/gui`).
- Przygotowane konto operatora (oraz konto z rolą `authorized` do testu odzyskiwania oryginału).
- Przygotowane pliki testowe:
  - poprawny plik wideo `.mp4` (w tym pionowy 9:16, jeśli dostępny),
  - opcjonalnie plik audio `.mp3`,
  - nieobsługiwany plik np. `.avi` lub pusty plik `0 B` do testu walidacji.

## Kroki scenariusza

| Krok | Akcja użytkownika | Oczekiwany wynik w GUI | Ostrzeżenia / miejsca do sprawdzenia |
|---|---|---|---|
| **1. Logowanie (błędne dane)** | Wpisz błędny login/hasło lub błędny kod 2FA i wyślij formularz. | Wyświetla się ogólny komunikat błędu (`err_login_invalid`) bez zdradzania, które pole jest błędne. | Brak domyślnych haseł i wartości w polach. |
| **2. Logowanie (poprawne)** | Wpisz poprawne dane + aktualny kod 2FA i zaloguj się. | Przejście do ekranu roboczego, widoczna nazwa użytkownika i rola. | Przycisk „Odzyskaj oryginał” aktywny tylko dla roli `authorized`. |
| **3. Wczytanie pliku** | Wybierz plik `.avi` (błąd), potem poprawny `.mp4`. Ustaw zakres i retencję (5–30 dni), kliknij „Anonimizuj”. | Przy `.avi` pojawia się błąd formatu i fokus idzie na pole pliku. Po wysłaniu `.mp4` status przechodzi przez „W kolejce” → „Przetwarzanie materiału” → „Gotowe do weryfikacji”. | Jeśli API zwróci `warnings` (np. `plates_inactive`, `txt_inactive`, `audio_stub`), pojawia się blok `#job-warnings` z informacją po polsku. |
| **4. Przegląd** | Odtwórz wideo, użyj suwaka osi czasu i kliknij wykrycie na liście (lub `Enter`/`Spacja`). | Ramki `bbox` rysują się na `<canvas>` dokładnie w obszarze obrazu (również z czarnymi pasami dla 9:16). Lista wykryć i oś czasu są zsynchronizowane. | Dla wykryć audio brak ramki na wideo; widoczny znacznik „Audio”. |
| **5. Korekta** | Odrzuć jedno wykrycie lub dodaj ręczną maskę (rysowaniem na obrazie lub formularzem klawiaturowym). | Lista aktualizuje status; pojawia się baner o nieaktualnym podglądzie (`stale_preview_msg`). | Przycisk **„Zatwierdź i opublikuj”** jest zablokowany z komunikatem powodu (`publish_disabled_stale`). |
| **6. Render** | Kliknij **„Zastosuj zmiany”**. | Rozpoczyna się ponowny render, status pokazuje postęp; po zakończeniu odświeża się link do podglądu i baner nieaktualnego podglądu znika. | W trakcie renderu przyciski edycji i publikacji są zablokowane. |
| **7. Zatwierdzenie** | Kliknij **„Zatwierdź i opublikuj”**. | Status zmienia się na „Opublikowano: 100%”, pojawia się komunikat potwierdzający. | Jeśli wcześniej było ostrzeżenie w `#job-warnings`, pozostaje widoczne. |
| **8. Raport** | Sprawdź tabelę „Podsumowanie raportu pliku” i kliknij **„Pobierz raport (JSON)”**. | Tabela pokazuje plik oraz liczby (lub `–` przy braku danej wartości). Pobrany plik ma bezpieczną nazwę `raport_<jobId>.json`. | Przy błędzie API (np. 404) widoczny jest komunikat i przycisk „Ponów pobieranie raportu”. |
| **9. Wylogowanie** | Kliknij **„Wyloguj”**, a następnie użyj przycisku **Wstecz** w przeglądarce. | Powrót do ekranu logowania z komunikatem „Wylogowano.”; stan, `<canvas>` i obiekty URL są wyczyszczone. Przycisk Wstecz nie pokazuje danych poprzedniej sesji. | Brak danych sesji w `localStorage` i `sessionStorage`. |
| **10. Błąd sieci / wygasła sesja** | Podczas sprawdzania statusu wyłącz sieć (lub wymuś odpowiedź `401` z API). | Przy braku sieci GUI ponawia próby i pokazuje `status_msg_net_retry`, a potem przycisk „Ponów sprawdzanie statusu”. Przy `401` wraca do logowania z informacją, co robił użytkownik. | Brak nieobsłużonych wyjątków w konsoli przeglądarki. |

## Ostateczny audyt kodu (do uruchomienia ręcznie)

### macOS / Linux (bash / zsh)
```bash
grep -rnE "innerHTML|outerHTML|insertAdjacentHTML|localStorage|sessionStorage|\balert\(|\bconfirm\(|\bprompt\(" src/gui/app.js src/gui/logic.js