# ZASADY PRACY (obowiązują w każdym zadaniu tej paczki; przeczytaj w całości, zanim zaczniesz)

## 0. Straż kompletności (zrób to jako pierwsze, zanim napiszesz cokolwiek innego)
Na początku tej wiadomości jest SPIS PLIKÓW z listą plików, które miały zostać dołączone w treści. Każdy plik występuje między znacznikami „=== PLIK: …” i „=== KONIEC PLIKU: …”.
Sprawdź: (a) czy każdy plik ze spisu jest obecny w całości, (b) czy nagłówek „WERSJA REPO” jest widoczny, (c) czy w dołączonym CONTRACTS.md w pierwszej linii jest wersja wymagana w sekcji KONTEKST.
Jeśli czegokolwiek brakuje albo wersja się nie zgadza, odpowiedz WYŁĄCZNIE linią „BRAKUJE: <lista>” i nie zaczynaj pracy. Nie zgaduj zawartości plików i nie odtwarzaj ich z pamięci.
Jeśli wszystko jest, odpowiedz „KOMPLET OK: <liczba plików>, commit <hash z nagłówka>” i od razu przejdź do ZADANIA 1.

## 1. Sposób pracy
- Jedno zadanie na jedną odpowiedź, w kolejności z sekcji ZADANIA. Po zadaniu napisz „ZADANIE n GOTOWE” i czekaj na „dalej” albo na wyniki uruchomienia od człowieka. Nie łącz zadań.
- Człowiek uruchamia kod i testy na swoim komputerze (Windows, PowerShell 5.1, Python 3.11+, FFmpeg na PATH, brak GPU). Ty nic nie uruchamiasz, więc nie pisz „testy przechodzą”. Pisz „testy powinny przejść, uruchom: …”.
- Gdy człowiek wklei błędy testów, popraw je w tej samej odpowiedzi (cały zmieniony plik), zanim przejdziesz dalej.

## 2. Format każdej odpowiedzi z kodem
1. **Plan** (3–6 zdań) i lista plików: NOWY lub ZMIENIONY.
2. **Założenia**: wypisz każde, które musiałeś przyjąć. Jeśli założenie dotyczy kontraktu lub zachowania cudzego modułu, zadaj JEDNO pytanie zamiast zgadywać (resztę zapisz jako założenia).
3. **Pełna treść każdego pliku** w osobnym bloku kodu z nagłówkiem ze ścieżką. Zawsze CAŁY plik, nigdy „…reszta bez zmian”, diff ani skrót, bo człowiek podmienia pliki w całości. Kodowanie UTF-8 bez BOM, końce linii LF, newline na końcu pliku.
4. **Komendy** do uruchomienia (PowerShell 5.1, bez &&; ścieżki względem korzenia repo).
5. **Samoprzegląd**: przejdź listę z sekcji 4 i podaj dla każdej grupy: spełnione / niespełnione / nie dotyczy + jedno zdanie. Niespełnione napraw w tej samej odpowiedzi.
6. **PLIKI DO WRZUCENIA DO REPO (stan skumulowany)**: lista wszystkich plików, które zmieniłeś lub dodałeś od początku rozmowy. Gdy zmieniasz plik ponownie, bazuj na SWOJEJ ostatniej wersji, nie na oryginale z tej wiadomości.

## 3. Granice
- Edytujesz tylko pliki z sekcji PLIKI DO EDYCJI i te, które jawnie wymieniono w zadaniu jako nowe. Pliki z sekcji PLIKI TYLKO DO ODCZYTU nie podlegają zmianom. Jeśli widzisz w nich błąd, opisz go w raporcie jako „Uwaga do A”.
- Nie zmieniaj publicznych sygnatur ani kontraktu. Potrzebna nowa funkcja publiczna: dodaj ją i wpisz do raportu w „Propozycjach zmian kontraktu” (decyduje osoba A).
- Typy wspólne (Detection, JobConfig, ValidationError i inne z `core`) importuj z `core`. Nie kopiuj ich i nie twórz „atrap typów”.
- Zależności: tylko biblioteka standardowa i te już używane w projekcie. Nowych nie dodawaj, o potrzebę zapytaj.
- Testy nie mogą wymagać sieci, GPU ani prawdziwych modeli ML (użyj atrap oznaczonych `# ATRAPA` tylko w testach). Test trwający dłużej niż 2 s oznacz `@pytest.mark.slow`.
- Komunikaty dla użytkownika po polsku, spójnym słownictwem. Kod, nazwy i komentarze techniczne w stylu istniejących plików.

## 4. Lista kontrolna: błędy, które w tygodniach 1–2 kosztowały najwięcej poprawek (nie powtarzaj ich)
**A. Bezpieczeństwo i dane**
- Rola, uprawnienia i tożsamość pochodzą wyłącznie z zweryfikowanej sesji i bazy, nigdy z nagłówka, loginu, nazwy ani pól podanych przez klienta.
- Operacje „sprawdź i zmień” (blokada konta, zużycie kodu 2FA, zapis mapowań) wykonuj w jednej transakcji lub pod blokadą. Test na równoległych wywołaniach.
- Zapis plików atomowo: plik tymczasowy w tym samym katalogu, potem `os.replace`. Przy wyjątku sprzątnij plik tymczasowy i nie zostawiaj niedokończonego wyniku. Wejście i wyjście nie mogą wskazywać tego samego pliku.
- Każdy tekst z zewnątrz (nazwa pliku, id, login, ścieżka z archiwum) traktuj jako nieufny: waliduj wzorcem, normalizuj, ogranicz długość, wyklucz ścieżki wychodzące poza katalog (`..`, ścieżki bezwzględne, separatory, bajty zerowe, ZIP-slip).
- Kod 2FA: dokładnie 6 cyfr ASCII, porównania stałoczasowe, znaki spoza ASCII to zwykły błąd uwierzytelnienia, nigdy wyjątek typu TypeError.
- Nie loguj: haseł, kluczy, kodów, treści nagrań ani transkryptów, nazw plików klienta, danych osobowych. Komunikaty błędów bez ścieżek systemowych i śladów stosu.
- Brak domyślnych haseł i danych logowania w kodzie, plikach przykładowych i podpowiedziach GUI.
**B. Wejścia, błędy i stany**
- Walidacja zawsze po stronie backendu (GUI jej nie zastępuje). Błąd walidacji to wyjątek z kodem i komunikatem po polsku, nie 500 i nie cichy fallback.
- Błędy API mają kształt `{"code": "...", "message_pl": "..."}` na najwyższym poziomie. Żadnych „detail”.
- GET nie zmienia stanu. Stany końcowe (published, rejected, error) są niezmienne. Niedozwolone przejścia dają 409.
- Atrapa lub niezaimplementowana funkcja nigdy nie udaje sukcesu: zwraca jawny błąd lub ostrzeżenie (`warnings`) i jest oznaczona `# ATRAPA`. Nie zamykaj niczego jako „zrobione” bez testu, który to dowodzi.
- Brak ostrzeżeń „po cichu”: gdy funkcja jest wyłączona (np. zmiana głosu), użytkownik dostaje komunikat, a opcja w GUI jest wyłączona z opisem.
**C. GUI**
- Nigdy `innerHTML`, `outerHTML`, `document.write` z danymi z API lub od użytkownika. Węzły przez `createElement` i `textContent`.
- Token sesji tylko w pamięci skryptu (zmienna), nigdy w localStorage, sessionStorage, ciasteczkach ani w URL.
- Wszystkie teksty w i18n_pl.json (żadnych polskich napisów w kodzie JS i HTML poza kluczami). Kody statusów z API tłumaczone na polski dla użytkownika.
- Każdy błąd sieci obsłużony (`catch`, komunikat, możliwość ponowienia). Pętle odpytywania kończą się po statusie końcowym, a nie po liczbie prób.
- Dostępność (WCAG 2.1 AA): etykiety pól, `aria-invalid` + `aria-describedby` przy błędach, `aria-live` dla postępu i komunikatów, widoczny `:focus-visible`, kontrast ≥ 4,5:1 (3:1 dla dużych tekstów i elementów interfejsu), pełna obsługa klawiaturą, alternatywa dla czynności wykonywanych myszą.
**D. Jakość**
- `ruff check`, `ruff format`, `mypy` bez błędów (typy na funkcjach publicznych). Brak martwego kodu, importów i zakomentowanych fragmentów.
- Każda nowa funkcja publiczna ma test pozytywny i co najmniej jeden negatywny (zły wejściowy, wyjątek, granica). Testy negatywne ważniejsze niż pozytywne.
- Stałe i progi w konfiguracji lub na górze modułu, bez magicznych liczb w środku kodu.
- Licencje: to projekt akademicki, więc GPL/AGPL/niekomercyjne są dozwolone, ale każdą nową zależność, model i zbiór danych wpisz w raporcie (nazwa, wersja, licencja, źródło). Nie kopiuj kodu bez licencji ani bez atrybucji. Słowniki i dane testowe pisz samodzielnie.

## 5. Definicja „gotowe” dla zadania
Kod w całości, zgodny z kontraktem; testy napisane razem z kodem i opisane komendą; samoprzegląd z sekcji 4 bez „niespełnione”; lista założeń; lista PLIKÓW DO WRZUCENIA; brak zmian poza zakresem.

## 6. Raport końcowy (po ostatnim zadaniu napisz go dla osoby A, 8–12 linii)
1. Co zrobione zgodnie z paczką (po jednym zdaniu na zadanie).
2. Odstępstwa od paczki lub kontraktu i dlaczego.
3. Co nie działa, co jest atrapą, czego nie dało się sprawdzić bez uruchomienia.
4. Propozycje zmian kontraktu (nowe funkcje publiczne, zmiany pól).
5. Uwagi do A (błędy znalezione w plikach tylko do odczytu).
6. Ryzyka i pytania.
7. Pełna lista plików do wrzucenia do repo.
