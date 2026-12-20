# Lista kontrolna WCAG 2.1 AA – Interfejs GUI

Stan z 2026-12-19 (po przeglądzie api/gui oraz Zadaniu 4). Punkt jest zaznaczony tylko wtedy, gdy ktoś go faktycznie sprawdził; przy każdym jest zapisane, czym.
Narzędzia: przeglądarka wbudowana w IDE (Chromium) z drzewem dostępności i prawdziwymi zdarzeniami klawiszy, `node --test tests/gui/logic.test.js`, `node --test tests/gui/wcag.test.js`, `node scripts/contrast_check.js` (wzór WCAG). **Nie sprawdzano czytnikiem ekranu (NVDA/JAWS), axe-core ani Lighthouse.**

## Spełnione i sprawdzone

| Kryterium | Nazwa | Status | Dowód |
|---|---|---|---|
| **1.1.1** | Treść nietekstowa | Spełnione (kod) | `<canvas>` ma alternatywę tekstową w postaci pełnej listy wykryć (`#detections-list`); elementy dekoracyjne mają `alt=""` / `aria-hidden="true"`, a przyciski/znaczniki na osi mają etykiety `aria-label`. Test: `tests/gui/wcag.test.js`. |
| **1.3.1** | Informacje i relacje | Spełnione | Pola formularzy mają `<label for>` lub `aria-describedby`, zakres i tryb głosu są w `<fieldset>`/`<legend>`. Sprawdzono w drzewie dostępności w przeglądarce (nazwy: „Login użytkownika”, „Język materiału”, „Okres retencji (5–30 dni)”, „NOWY kod 2FA (6 cyfr)”, „Modyfikacja głosu Dostępne wkrótce.”). |
| **1.4.3** | Kontrast – wybrane kolory | Spełnione | Błędy `#7f1d1d` na `#fef2f2` 9,16:1; ostrzeżenia `#78350f` na `#fef3c7` 8,15:1 (obliczone wzorem WCAG). |
| **1.4.3** | Kontrast – całość (zmienne CSS) | Spełnione | Zweryfikowane skryptem `node scripts/contrast_check.js` (progi: 4,5:1 tekst, 3,0:1 fokus/grafika). Wynik skryptu wklejony poniżej. |
| **2.1.1** | Klawiatura (zakładki) | Spełnione | Strzałka w prawo przeniosła fokus i zaznaczenie z „Do sprawdzenia” na „Zatwierdzone”, `Home` wróciła do pierwszej, `End` przeszła na ostatnią; nieaktywna zakładka ma `tabindex=-1`. Sprawdzono: `browser_press_key` + odczyt `document.activeElement` i `aria-selected`. |
| **2.1.1** | Klawiatura (reszta) | Spełnione (kod) | Logowanie, formularz zadania, oś czasu, wybór wykrycia (`Enter`/`Spacja`), ręczne dodawanie maski z klawiatury i okna modalne (`<dialog>`, `Escape`) obsługiwane bez myszy. Testy: `tests/gui/logic.test.js`, `tests/gui/wcag.test.js`. |
| **2.4.1** | Pomijanie bloków | Spełnione | W `src/gui/index.html` istnieje link „Przejdź do głównej treści” (klucz `skip_to_main`) prowadzący do `<main>`. Test: `tests/gui/wcag.test.js`. |
| **2.4.7** | Widoczny fokus | Spełnione | Reguła `:focus-visible` zdefiniowana w `src/gui/styles.css` (kontrast obrysu `>= 3:1` sprawdzany przez `scripts/contrast_check.js` oraz `tests/gui/wcag.test.js`). |
| **3.1.1** | Język strony i tekst | Spełnione | `<html lang="pl">`; całe tekstowe UI, komunikaty walidacji, błędów sieci, restore i ostrzeżeń są w `src/gui/i18n_pl.json`. Sprawdzono testem `słownik: każdy klucz użyty w kodzie i HTML istnieje, brak angielskich nazw statusów`. Ograniczenie: komunikaty z `message_pl` serwera pochodzą z API (po polsku). |
| **3.3.1** | Identyfikacja błędu | Spełnione | Błędny zakres, plik i retencja dostają `aria-invalid="true"` i `aria-describedby` wskazujące na komunikat. Sprawdzono w przeglądarce. |
| **3.3.3** | Sugestie korekty błędów | Spełnione | Komunikaty podają dozwolone formaty (MP4, MOV, MP3) i przedział retencji 5–30 dni. Sprawdzono testami `pusty plik i za duży plik` oraz `formaty: tylko MP4, MOV, MP3`. |
| **4.1.2** | Nazwa, rola, wartość | Spełnione | Sprawdzono w drzewie dostępności: role `tab`, `region`, `slider`, `combobox`, `spinbutton`, `checkbox`, `radio` (opcja „Modyfikacja głosu” ma stan `disabled`), przyciski mają nazwy. Okna modalne to `<dialog>` otwierane `showModal()`. |
| **4.1.3** | Komunikaty o stanie (postęp i ostrzeżenia) | Spełnione (DOM) / NVDA do sprawdzenia ręcznie | Region `role="status"` (`aria-live="polite"`) oraz blok `#job-warnings` aktualizują teksty po polsku (sprawdzone obserwatorem mutacji w przeglądarce). Odsłuch w czytniku ekranu: patrz `docs/wcag_test_nvda.md`. |

## Wynik `node scripts/contrast_check.js`
Analiza kontrastu: src/gui/styles.css (zmienne CSS: 14)
--------------------------------------------------------------------------------
[PASS] Tekst główny na tle strony: 16.98:1 (min 4.5:1) | #111827 (fallback) vs #f9fafb (fallback)
[PASS] Tekst główny na karcie/panelu: 17.74:1 (min 4.5:1) | #111827 (fallback) vs #ffffff (fallback)
[PASS] Tekst pomocniczy (muted) na panelu: 7.56:1 (min 4.5:1) | #4b5563 (fallback) vs #ffffff (fallback)
[PASS] Przycisk główny (tekst na --primary): 6.39:1 (min 4.5:1) | #ffffff (fallback) vs --primary
[PASS] Przycisk niebezpieczny (tekst na --danger): 6.54:1 (min 4.5:1) | #ffffff (fallback) vs --danger
[PASS] Tekst błędu na panelu: 6.54:1 (min 4.5:1) | --danger vs #ffffff (fallback)
[PASS] Ramka fokusu (:focus-visible) na tle strony: 6.11:1 (min 3.0:1) | #0b57d0 (fallback) vs #f9fafb (fallback)
[PASS] Ramka fokusu (:focus-visible) na panelu: 6.39:1 (min 3.0:1) | #0b57d0 (fallback) vs #ffffff (fallback)
--------------------------------------------------------------------------------
Wynik: wszystkie 8 par(y) spełniają próg WCAG 2.1 AA.

## Do sprawdzenia ręcznie / w kolejnych iteracjach
- [ ] **Czytnik ekranu (NVDA)**: ogłaszanie postępu, błędów, ostrzeżeń i modali sprawdzić ręcznie według instrukcji w `docs/wcag_test_nvda.md`.
- [ ] **1.2.2 Napisy (rozszerzone)**: integracja z prawdziwym odtwarzaczem `<video>` i obsługa ścieżek `<track kind="captions">` dla transkrypcji audio.
- [ ] **1.4.10 Dopasowanie do ekranu (Reflow)**: pełne testy przy powiększeniu przeglądarki do 400% (szerokość 320 px) po podpięciu prawdziwego strumienia wideo.
- [ ] **2.1.4 Skróty klawiszowe jednoklawiszowe**: konfigurowalne skróty dla redaktorów (np. spacja = pauza, `A` = zatwierdź detekcję) z możliwością wyłączenia.
- [ ] **2.4.3 Kolejność fokusu**: audyt axe-core / Lighthouse po dodaniu podglądu transmisji na żywo (`/streams`).