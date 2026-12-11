# Lista kontrolna WCAG 2.1 AA – Interfejs GUI

## Kryteria spełnione w szkielecie (Tydzień 1)
- [x] **1.1.1 Treść nietekstowa**: Elementy graficzne (nakładki `bbox` oraz znaczniki osi czasu) posiadają opisowe atrybuty `aria-label`.
- [x] **1.3.1 Informacje i relacje**: Wszystkie pola formularzy (logowanie, ustawienia zadania, modal 2FA) są powiązane z elementami `<label for="...">` oraz pogrupowane w `<fieldset>` i `<legend>`.
- [x] **1.4.3 Kontrast (minimalny)**: Zastosowano paletę kolorów zapewniającą kontrast tekstu powyżej 7:1 oraz przycisków akcji powyżej 4.5:1.
- [x] **2.1.1 Klawiatura**: Cały przepływ (logowanie, zmiana parametrów, obsługa osi czasu `<input type="range">`, przełączanie zakładek strzałkami, zatwierdzanie/odrzucanie detekcji oraz modal 2FA) jest w pełni obsługiwany bez użycia myszy.
- [x] **2.4.1 Pomijanie bloków**: Dodano link „Przejdź do głównej treści” (`.skip-link`) widoczny po otrzymaniu fokusu.
- [x] **2.4.7 Widoczny fokus**: Zdefiniowano globalny styl `:focus-visible` z wyraźną ramką `3px solid #d97706`.
- [x] **3.1.1 Język strony**: Ustawiono atrybut `<html lang="pl">`, a cały tekst pochodzi z pliku `src/gui/i18n_pl.json`.
- [x] **4.1.2 Nazwa, rola, wartość**: Zastosowano semantyczne znaczniki (`<dialog>`, `<main>`, `<aside>`, `<header>`, `<footer>`) oraz role ARIA (`tablist`, `tab`, `tabpanel`, `alert`, `status`).

## Kryteria spełnione w Tygodniu 2 (ekran wczytania i konfiguracji)
- [x] **3.3.1 Identyfikacja błędu**: Błędne dane wejściowe (np. nieobsługiwany format `.avi`, plik powyżej 2 GB, pusty zakres anonimizacji, retencja spoza przedziału `5–30` dni) są wykrywane automatycznie, oznaczane atrybutem `aria-invalid="true"` i opisywane tekstowo po polsku.
- [x] **3.3.3 Sugestie korekty błędów**: Każdy komunikat walidacji wskazuje prawidłowy zakres lub dozwolone formaty (np. lista obsługiwanych rozszerzeń `MP4, MOV, MKV, WEBM, WAV, MP3` lub przedział `5–30 dni`).
- [x] **4.1.3 Komunikaty o stanie**: Komunikaty błędów walidacji korzystają z `role="alert"` i `aria-live="assertive"`, a zmiany statusu i paska postępu zadania (`GET /jobs/{id}`) są ogłaszane przez `role="status"` i `aria-live="polite"` bez przenoszenia fokusu użytkownika.

## Kryteria do zrobienia w kolejnych iteracjach
- [ ] **1.2.2 Napisy (rozszerzone)**: Integracja z rzeczywistym odtwarzaczem `<video>` i obsługa ścieżek `<track kind="captions">` dla transkrypcji audio.
- [ ] **1.4.10 Dopasowanie do ekranu (Reflow)**: Pełne testy przy powiększeniu przeglądarki do 400% (szerokość 320 px) po podpięciu prawdziwego strumienia wideo.
- [ ] **2.1.4 Skróty klawiszowe jednoklawiszowe**: Dodanie konfigurowalnych skrótów dla redaktorów (np. spacja = pauza, `A` = zatwierdź detekcję) z możliwością ich wyłączenia.
- [ ] **2.4.3 Kolejność fokusu**: Audyt automatyczny narzędziem axe-core / Lighthouse po dodaniu podglądu transmisji na żywo (`/streams`).