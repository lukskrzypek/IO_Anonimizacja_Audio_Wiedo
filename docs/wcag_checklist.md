# Lista kontrolna WCAG 2.1 AA – Interfejs GUI

Stan z 2026-12-12 (po przeglądzie api/gui). Punkt jest zaznaczony tylko wtedy, gdy ktoś go faktycznie sprawdził; przy każdym jest zapisane, czym.
Narzędzia: przeglądarka wbudowana w IDE (Chromium) z drzewem dostępności i prawdziwymi zdarzeniami klawiszy, `node --test tests/gui/logic.test.js`,
obliczenie kontrastu (wzór WCAG). **Nie sprawdzano czytnikiem ekranu (NVDA/JAWS), axe-core ani Lighthouse.**

## Spełnione i sprawdzone
- [x] **1.3.1 Informacje i relacje**: pola formularzy mają `<label for>` lub `aria-describedby`, zakres i tryb głosu są w `<fieldset>`/`<legend>`. Sprawdzono: drzewo dostępności w przeglądarce (nazwy: „Login użytkownika”, „Język materiału”, „Okres retencji (5–30 dni)”, „NOWY kod 2FA (6 cyfr)”, „Modyfikacja głosu Dostępne wkrótce.”).
- [x] **2.1.1 Klawiatura (zakładki)**: strzałka w prawo przeniosła fokus i zaznaczenie z „Do sprawdzenia” na „Zatwierdzone”, `Home` wróciła do pierwszej, `End` przeszła na ostatnią; nieaktywna zakładka ma `tabindex=-1`. Sprawdzono: `browser_press_key` + odczyt `document.activeElement` i `aria-selected`. Zakres tego punktu: tylko zakładki (pozostałe elementy w osobnym wpisie niżej).
- [x] **3.1.1 Język strony i tekst**: `<html lang="pl">`; całe tekstowe UI, komunikaty walidacji, błędów sieci, restore i ostrzeżeń są w `src/gui/i18n_pl.json`. Sprawdzono: test `słownik: każdy klucz użyty w kodzie i HTML istnieje, brak angielskich nazw statusów` (`node --test`). Ograniczenie: komunikaty z `message_pl` serwera pochodzą z API (po polsku).
- [x] **3.3.1 Identyfikacja błędu**: błędny zakres, plik i retencja dostają `aria-invalid="true"` i `aria-describedby` wskazujące na komunikat. Sprawdzono w przeglądarce: po wysłaniu formularza z pustym zakresem wszystkie trzy checkboxy miały `aria-invalid=true` i `aria-describedby=scope-error`; po zaznaczeniu jednego atrybuty zniknęły; brak pliku i retencja 4 dały komunikaty po polsku, fokus poszedł na pole pliku.
- [x] **3.3.3 Sugestie korekty błędów**: komunikaty podają dozwolone formaty (MP4, MOV, MP3) i przedział retencji 5–30 dni; pusty plik: „Wybierz plik MP4, MOV lub MP3.”. Sprawdzono: test `pusty plik i za duży plik`, `formaty: tylko MP4, MOV, MP3`, komunikat „Wybierz plik MP4, MOV lub MP3.” w przeglądarce.
- [x] **4.1.3 Komunikaty o stanie (postęp)**: region `role="status"` (`aria-live="polite"`) zawiera nazwę statusu i procent. Sprawdzono: obserwator mutacji w przeglądarce zapisał kolejne teksty „W kolejce: 0%”, „W kolejce: 10%”, „Przetwarzanie materiału: 40%”, „Przetwarzanie materiału: 75%”, „Gotowe do weryfikacji: 100%”. Tego, co faktycznie wypowiada czytnik ekranu, nie sprawdzano.
- [x] **4.1.3 Komunikaty o stanie (ostrzeżenia)**: blok `#job-warnings` (`role="status"`) pokazuje ostrzeżenia po polsku („Uwaga: wykrywanie tablic rejestracyjnych jest nieaktywne.” itd.). Sprawdzono: przeglądarka, zadanie z mocka (`plates_inactive`, `txt_inactive`).
- [x] **4.1.2 Nazwa, rola, wartość**: Sprawdzono w drzewie dostępności: role `tab`, `region`, `slider`, `combobox`, `spinbutton`, `checkbox`, `radio` (opcja „Modyfikacja głosu” ma stan `disabled`), przyciski mają nazwy. Okno odzyskiwania to `<dialog>` otwierany `showModal()`.
- [x] **1.4.3 Kontrast – wybrane kolory**: błędy `#7f1d1d` na `#fef2f2` 9,16:1; ostrzeżenia `#78350f` na `#fef3c7` 8,15:1 (obliczone wzorem WCAG). Pozostałe kolory (przyciski, tło) w tej sesji nie były liczone, patrz „Do sprawdzenia”.

## Zaznaczone wcześniej, a nie potwierdzone w tej sesji (odznaczone)
- [ ] **1.1.1 Treść nietekstowa**: kod nadaje `aria-label` nakładkom `bbox` i znacznikom osi czasu (`renderPreviewAndTimeline`), ale w przeglądarce nie odczytano ich nazw. Do sprawdzenia w drzewie dostępności przy wykryciu na osi.
- [ ] **1.4.3 Kontrast – całość**: zapis „tekst powyżej 7:1, przyciski powyżej 4.5:1” nie był liczony dla wszystkich par kolorów. Do zmierzenia (axe-core lub ręcznie).
- [ ] **2.1.1 Klawiatura – reszta**: logowanie, suwak osi czasu, modal 2FA (Escape, fokus po zamknięciu) i przyciski wykryć nie były przechodzone klawiaturą w całości. Sprawdzono tylko zakładki (wyżej) oraz fokus na pierwszym polu po wejściu i po błędzie.
- [ ] **2.4.1 Pomijanie bloków**: link „Przejdź do głównej treści” istnieje w drzewie dostępności (pierwszy element), ale jego widoczność po `Tab` nie była sprawdzana wizualnie.
- [ ] **2.4.7 Widoczny fokus**: reguła `:focus-visible` (`3px solid #d97706`) jest w CSS, kontrast obrysu na bieli 3,19:1 (pomiar z poprzedniego przeglądu); wizualnego sprawdzenia na wszystkich kontrolkach nie wykonano.

## Do zrobienia w kolejnych iteracjach
- [ ] **1.2.2 Napisy (rozszerzone)**: integracja z prawdziwym odtwarzaczem `<video>` i obsługa ścieżek `<track kind="captions">` dla transkrypcji audio.
- [ ] **1.4.10 Dopasowanie do ekranu (Reflow)**: pełne testy przy powiększeniu przeglądarki do 400% (szerokość 320 px) po podpięciu prawdziwego strumienia wideo.
- [ ] **2.1.4 Skróty klawiszowe jednoklawiszowe**: konfigurowalne skróty dla redaktorów (np. spacja = pauza, `A` = zatwierdź detekcję) z możliwością wyłączenia.
- [ ] **2.4.3 Kolejność fokusu**: audyt axe-core / Lighthouse po dodaniu podglądu transmisji na żywo (`/streams`).
- [ ] **Czytnik ekranu**: ogłaszanie postępu, błędów i ostrzeżeń sprawdzić w NVDA (nie wykonano).
