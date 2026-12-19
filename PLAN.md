# PLAN.md – plan projektu (7 tygodni + 1 rezerwowy)

Osoby: **A** (Cursor + agent; wideo, integracja, RTSP), **B** Kamil (dźwięk, bezpieczeństwo, 2FA), **C** Arkadiusz (GUI, API, raporty, retencja).
B i C pracują z chatbotem, więc dostają samodzielne paczki zadań (`PACZKI_B_C.md`).
Sprzęt: rozwój na laptopach (profil `dev`, CPU, małe modele), testy i demo na RTX 3060 Ti 8 GB (profil `gpu`).

## Zasady pracy
- Raport tygodniowy: jedna fraza (kolumna „Fraza"). W piątek każdy dopisuje swoją część.
- Kontrakty (`CONTRACTS.md`) zamrażamy w tyg. 1, a po tygodniu 4 zmieniamy je tylko w uzasadnionych wypadkach.
- Punkty kontrolne GPU: **tyg. 2** (smoke test na 3060 Ti: czy modele mieszczą się w 8 GB, ile klatek/s), **tyg. 4** (demo beta), **tyg. 6** (RTSP), **tyg. 7** (benchmark).
- Zbiór testowy (ręcznie oznaczone nagrania PL/EN: twarze, tablice, tekst, mowa z danymi osobowymi) zbieramy od tyg. 1. Każdy dokłada nagrania i oznaczenia, A pilnuje formatu.
- **Nikt nie czeka na cudzy kod w trakcie tygodnia.** Zależności są tylko od poprzednich tygodni, a gdy czegoś brakuje, używamy atrapy (mocka) zgodnej z `CONTRACTS.md`. Opóźnienie jednej osoby przesuwa wtedy tylko integrację, nie pracę pozostałych (tabela „Zależności i obejścia” na końcu).

## Tydzień 1 – Fundamenty
- **A:** repo, `AGENTS.md`, `CONTRACTS.md` zatwierdzone, szkielet pipeline (FFmpeg decode/encode), walidacja formatu/kodeku/długości/rozdzielczości (FR-01), profile `dev`/`gpu`.
- **B:** biblioteka `security`: AES-256-GCM, derywacja klucza, magazyn zaszyfrowany, TOTP, log audytowy (testy).
- **C:** szkielet GUI po polsku z mockiem API (FastAPI + HTML), ekran główny wg szkicu z sekcji 9, checklista WCAG.
- **Gotowe gdy:** `pytest` zielony, GUI uruchamia się na danych przykładowych, plik zwalidowany przez pipeline.
- **Fraza:** „Szkielet projektu i kontrakty gotowe"

## Tydzień 2 – Detekcja
- **A:** detekcja twarzy i tablic, blur na pliku; smoke test GPU.
- **B:** moduł `audio`: ASR (Whisper/faster-whisper, PL/EN), wykrywanie danych osobowych (regex + NER), wyciszanie.
- **C:** ekran wczytania pliku, wybór zakresu (Face/TXT/Audio), tryb głosu, retencja, status zadania z mock API.
- **Gotowe gdy:** na próbce 30 s powstaje plik z zamaskowanymi twarzami/tablicami; audio zwraca `Detection`.
- **Fraza:** „Pierwsze maskowanie obrazu i mowy"

## Tydzień 3 – Integracja
> B i C pracują nad tygodniami 3 i 4 łącznie (jedna paczka na moduł: `packs/*_tydzien3-4.md`), dostarczają w czwartek tygodnia 4. W połowie tylko szybki test dymny ich gałęzi. Przegląd (P4) po obu tygodniach naraz.
> Gałąź A: `a/tydzien-3`. Tag `tydzien-2-przed-naprawa` = `b254e66`; tag `tydzien-2-po-naprawie` = merge `8465733`.
- **A:** OCR tekstu w kadrze, wpięcie modułu audio do pipeline (jeśli audio od B nie jest gotowe: atrapa, wpięcie w tyg. 4), pseudonimizacja (zaszyfrowane fragmenty przez `security`) wraz z mechaniką odtwarzania oryginału (`restore_original`, z atrapą autoryzacji).
- **B:** dopracowanie ASR pod próg WER, zarządzanie kluczami (rotacja, kopia zapasowa), sprawdzenie `security` na danych z pipeline'u. (Magazyn mapowań powstał już w tyg. 1.)
- **C:** podgląd z maską, lista wykrytych elementów, korekta (dodaj/usuń maskę), zatwierdzenie.
- **Gotowe gdy:** pełny przebieg pliku do podglądu na maszynie z GPU.
- **Fraza:** „Pełny pipeline pliku w wersji roboczej"

### Odstępstwa tygodnia 3
- Tablice: gotowe wagi YOLOv9 z `open-image-models` zamiast treningu YOLOX (A3.4). YOLOX zostaje rezerwą.
- Protokół pomiaru: wynik główny zależy od rozmiaru obiektu (twarze: WIDER FACE val ≥ 32 px; tablice: PP4AV ≥ 24 px). Progi czekają na zatwierdzenie prowadzącego (`docs/zbior_testowy.md`).
- Skuteczność poniżej celów (twarze 97%, tablice 95%, tekst 95%, WER ≤ 10%) świadomie odłożona po becie (`PLAN_TYDZIEN4.md`, `docs/analiza_pp4av.md`).
- Pomiary na RTX z tygodnia 3 przesunięte; lista w `PLAN_TYDZIEN4.md`, sekcja „ZAPISANE NA PÓŹNIEJ”. Część bench (`bench_gpu`, próbne NVENC, VRAM YuNet + Whisper small) jest w `docs/pomiary/` z 2026-12-17.

## Tydzień 4 – BETA (do pokazania)
- **A:** integracja end-to-end, podmiana mocka API od C na prawdziwe wywołania (po jednym endpoincie; GUI działa na mocku do chwili podmiany), skrypt demo, zamrożenie zakresu beta.
- **B:** poprawki błędów audio i szyfrowania, testy bezpieczeństwa (2FA, magazyn), wsparcie A przy wpięciu audio. (Logowanie w GUI podpina C.)
- **C:** logowanie z 2FA w GUI (na mocku, według `authenticate` od B), podstawowy raport pliku, poprawki GUI po integracji.
- **Zakres beta:** pliki (bez RTSP), logowanie 2FA, twarze/tablice/tekst/mowa (wyciszanie), podgląd i korekta, publikacja, raport pliku.
- **Fraza:** „Beta: login → anonimizacja → podgląd → publikacja"

## Tydzień 5 – Funkcje zaawansowane
- **A:** śledzenie obiektów i odbić (lustro/szyba), wyjątek reportera (embedding twarzy ze zdjęć), wpięcie `authorize_restore` od B do endpointu `restore`.
- **B:** modyfikacja głosu (zmiana częstotliwości), autoryzacja odzyskiwania (`authorize_restore`: rola `authorized`, ponowne 2FA, log audytowy). Mechanikę odtwarzania napisał A w tyg. 3.
- **C:** statystyki globalne i eksport CSV, mechanizm retencji (usuwanie po 5–30 dniach), przycisk i ekran odzyskiwania oryginału (na mocku `POST /jobs/{id}/restore`), mock endpointów transmisji `/streams` pod tydzień 6.
- **Fraza:** „Śledzenie, wyjątek reportera, odzyskiwanie, statystyki"

## Tydzień 6 – Transmisja na żywo
- **A:** RTSP wejście i wyjście, przetwarzanie fragmentami, opóźnienie ≤ 15 s (kluczowy tydzień, najwięcej pracy mocnym modelem).
- **B:** ASR strumieniowy (okna czasowe), synchronizacja audio z obrazem.
- **C:** tryb „na żywo" w GUI (na mocku `/streams` z tyg. 5, A podmienia go na prawdziwy), audyt WCAG.
- **Fraza:** „Transmisja na żywo działa w prototypie"

## Tydzień 7 – Jakość i pomiary
- **A:** wydajność 4K, benchmark progów (twarze 97%, tablice 95%, tekst 95%).
- **B:** pomiar WER (cel ≤ 10%), test odporności na odtworzenie tożsamości (NFR-05), przegląd bezpieczeństwa.
- **C:** testy GUI i klawiatury, dokumentacja użytkownika.
- **Fraza:** „Progi zmierzone, poprawki wydajności"

## Tydzień 8 – Rezerwa (można skrócić lub pominąć, jeśli benchmarki z tyg. 7 przejdą)
Poprawki po benchmarkach, dokumentacja końcowa, prezentacja.
- **Fraza:** „Wersja końcowa i dokumentacja"

## Zależności i obejścia
| Tydz. | Kto potrzebuje | Czego | Obejście, gdy brak |
|---|---|---|---|
| 3 | A | modułu `audio` od B (z tyg. 2) | atrapa audio (zwraca pustą listę, kopiuje dźwięk); wpięcie przesuwamy na tyg. 4 |
| 3 | A | biblioteki `security` od B (z tyg. 1) | atrapa szyfrowania w profilu `dev`, podmiana po dostarczeniu |
| 4 | A | GUI od C | A nie czeka: GUI działa na mocku, a A podmienia endpointy po jednym |
| 4 | C | `authenticate` od B | mock logowania w GUI, podmiana na prawdziwe przy integracji |
| 5 | A | `authorize_restore` od B | atrapa przepuszczająca tylko w profilu `dev`; w `gpu` brak atrapy |
| 6 | C | endpointów `/streams` | mock z tyg. 5 według `CONTRACTS.md` v0.2 |

## Ryzyka
| Ryzyko | Co robimy |
|---|---|
| 4K i 15 s opóźnienia na 8 GB VRAM | Detekcja na obrazie przeskalowanym, modele sekwencyjnie, NVDEC/NVENC; sprawdzamy już w tyg. 2 i 6 |
| Progi skuteczności (tablice, OCR po polsku) | Zbiór testowy od tyg. 1, bufor na fine-tuning w tyg. 5 |
| Rozjazd modułów B/C z rdzeniem | Kontrakty, mock API, integracja w tyg. 3–4 |
| Licencje bibliotek (np. YOLO/AGPL) | Wybór modeli zapisujemy w `docs/decyzje.md`, a w razie potrzeby wybieramy alternatywy |
| Mało tokenów w Cursorze | Podział modeli i zasady z `AGENTS.md` |
