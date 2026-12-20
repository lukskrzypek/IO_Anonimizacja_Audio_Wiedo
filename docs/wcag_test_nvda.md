# Instrukcja ręcznego testu dostępności z czytnikiem ekranu NVDA

Ten dokument opisuje ręczny test z czytnikiem **NVDA** (Windows). Punkty wymagające odsłuchu w czytniku ekranu są oznaczone w `docs/wcag_checklist.md` jako **do sprawdzenia ręcznie** i nie mogą być odznaczone wyłącznie testem automatycznym.

## Wymagania wstępne
- System Windows z zainstalowanym **NVDA** (zalecana najnowsza stabilna wersja).
- Przeglądarka Chrome, Edge lub Firefox (100% powiększenia).
- Uruchomiona aplikacja GUI i przygotowane konto testowe (operator oraz rola `authorized`).

## Scenariusze testowe

### 1. Pominięcie bloków (2.4.1) i nagłówki
1. Otwórz stronę logowania / aplikacji i naciśnij `Tab`.
2. **Oczekiwany komunikat:** NVDA odczytuje link „Przejdź do głównej treści” (odnośnik).
3. Naciśnij `Enter`.
4. **Oczekiwany efekt:** fokus przenosi się na główny obszar treści (`<main>`).

### 2. Logowanie, błędy i `autocomplete` (1.3.1, 3.3.1)
1. Przejdź klawiszem `Tab` po polach: login, hasło, kod 2FA.
2. **Oczekiwany komunikat:** dla każdego pola NVDA odczytuje jego etykietę (`<label>`), typ pola (np. „pole hasła”).
3. Wyślij formularz z błędnymi danymi.
4. **Oczekiwany komunikat:** NVDA automatycznie odczytuje komunikat błędu bez konieczności ręcznego szukania go w DOM (region `role="alert"` / `aria-live`).

### 3. Komunikaty statusu i ostrzeżenia (4.1.3)
1. Uruchom zadanie anonimizacji.
2. **Oczekiwany komunikat:** NVDA ogłasza zmianę statusu zadania (np. w kolejce / przetwarzanie / gotowe do weryfikacji) oraz ostrzeżenia, jeśli wynik nie jest w pełni zanonimizowany.

### 4. Podgląd, `<canvas>` i lista wykryć (1.1.1, 2.1.1)
1. Przejdź klawiszem `Tab` do osi czasu i listy wykryć.
2. **Oczekiwany komunikat:** zamiast nieczytelnej zawartości `<canvas>` użytkownik ma dostęp do listy tekstowej wykryć; każdy element odczytuje typ, czas, pewność i status.
3. Wybierz element klawiszem `Enter` lub `Spacja`.
4. **Oczekiwany komunikat:** NVDA ogłasza wybrane wykrycie z czasem i statusem (region `aria-live`).

### 5. Okna modalne (odrzucenie zadania / odzyskanie oryginału) (2.1.2, 2.4.3)
1. Otwórz modal „Odrzuć materiał” lub „Odzyskaj oryginał”.
2. **Oczekiwany komunikat:** NVDA ogłasza tytuł okna dialogowego i przenosi fokus do środka.
3. Naciśnij kilkukrotnie `Tab` — fokus nie ucieka poza dialog.
4. Naciśnij `Escape`.
5. **Oczekiwany efekt:** okno się zamyka, a fokus wraca na przycisk, który je otworzył.

## Rejestr wyników (uzupełnia tester)

| Scenariusz | Data | Wersja NVDA / przeglądarki | Wynik (PASS / FAIL) | Uwagi |
|---|---|---|---|---|
| 1. Pominięcie bloków | | | | |
| 2. Logowanie i błędy | | | | |
| 3. Komunikaty statusu (`aria-live`) | | | | |
| 4. Lista wykryć i `<canvas>` | | | | |
| 5. Okna modalne i `Escape` | | | | |