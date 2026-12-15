# Scenariusz ręcznego testu ekranu przeglądu (Zadanie 1)

## Przygotowanie
1. Uruchom serwer lokalny (`uvicorn api.main:app --app-dir src`) i otwórz `http://127.0.0.1:8000/`.
2. Zaloguj się na konto redaktora, wybierz plik `.mp4` (lub `.mp3` dla wariantu audio) i kliknij **Anonimizuj**.
3. Poczekaj, aż pasek postępu osiągnie `100%` (status „Gotowe do weryfikacji: 100%”).

## Kroki testowe
1. **Odtwarzanie podglądu i nakładka `<canvas>`:**
   * Kliknij **Odtwórz / Wstrzymaj** lub przesuń suwak osi czasu.
   * Sprawdź, czy na obrazie wideo pojawiają się ramki detekcji wyłącznie w przedziale `start_ms`–`end_ms` oraz czy mają etykietę tekstową z typem i statusem (np. `Twarz [automatyczne]`), a nie tylko kolor.
   * Zweryfikuj podpowiedź pod nagłówkiem informującą, że ramka obejmuje cały odcinek czasowy.
2. **Lista wykryć i filtrowanie:**
   * Zmień filtr **Filtruj wg typu** (np. `Dane w mowie` dla detekcji audio) oraz **Filtruj wg statusu**.
   * Przejdź klawiszem `Tab` na kartę wykrycia na liście i naciśnij `Enter` — odtwarzacz przeskoczy do `start_ms` wykrycia, a region `aria-live` ogłosi wybór.
3. **Odrzucanie i przywracanie wykrycia:**
   * Kliknij **Odrzuć wykrycie** przy wybranej pozycji. Ramka zniknie z podglądu na żywo, a nad odtwarzaczem pojawi się żółty baner: *„Zmiany nie są jeszcze widoczne w podglądzie...”*.
   * Sprawdź, czy przycisk **Zatwierdź i opublikuj** na dole ekranu jest zablokowany wraz z opisem przyczyny.
   * Kliknij **Przywróć** na odrzuconym elemencie — status wróci do `automatyczne`.
4. **Dodawanie maski ręcznej (mysz oraz klawiatura):**
   * **Myszą:** kliknij **Rysuj maskę na obrazie**, przeciągnij prostokąt na klatce wideo — nowa maska (`ręczne`) pojawi się na liście.
   * **Klawiaturą:** kliknij **+ Dodaj maskę (formularz)**, wpisz błędne dane (np. `Szerokość = 150`), kliknij **Dodaj maskę** i sprawdź komunikaty błędów (`aria-invalid`). Popraw wartości i zatwierdź.
5. **Ponowny render i decyzja końcowa:**
   * Kliknij **Zastosuj zmiany** na banerze. Obserwuj pasek postępu renderowania; po zakończeniu baner zniknie, link podglądu odświeży się, a przycisk **Zatwierdź i opublikuj** stanie się aktywny.
   * Kliknij **Odrzuć materiał** i sprawdź, czy otwiera się własne okno dialogowe (klawisz `Escape` lub **Anuluj** zamyka okno bez odrzucenia).
6. **Ostrzeżenia:**
   * Uruchom zadanie z odznaczonym zakresem `TXT` lub `Face` i upewnij się, że blok `#job-warnings` (`role="status"`) pozostaje widoczny na ekranie przeglądu.

## Stan WCAG 2.1 AA dla ekranu przeglądu
* **Spełnione (zweryfikowane w kodzie i testach):**
  * **1.1.1 Treść nietekstowa:** element `<canvas>` jest powiązany przez `aria-describedby="detections-list-desc"` z pełną tekstową listą wykryć po prawej stronie.
  * **1.4.1 Użycie koloru:** ramki na `<canvas>` rozróżniają typy i statusy wzorem linii (`setLineDash`) oraz etykietą tekstową (`Typ [Status]`).
  * **2.1.1 Klawiatura:** rysowanie maski myszą ma pełną alternatywę w postaci formularza klawiaturowego (`#manual-mask-form`); karty wykryć obsługują `Tab` + `Enter`/`Space`.
  * **3.3.1 / 3.3.3 Identyfikacja i sugestie błędów:** pola formularza maski otrzymują `aria-invalid="true"` oraz komunikaty po polsku wskazujące dopuszczalne zakresy.
  * **4.1.3 Komunikaty o stanie:** wybór wykrycia (`#det-selection-live`), baner nieaktualnego podglądu (`#stale-preview-banner`) oraz ostrzeżenia (`#job-warnings`) używają `role="status"` i `aria-live="polite"`.
* **Do sprawdzenia ręcznego (czytnik ekranu NVDA / przeglądarka):**
  * Rzeczywiste odczytywanie komunikatów `aria-live` w NVDA podczas nawigacji po liście wykryć oraz po otwarciu `<dialog id="reject-dialog">`.
