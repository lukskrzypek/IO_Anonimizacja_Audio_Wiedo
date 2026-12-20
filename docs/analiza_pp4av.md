# Analiza niskich wyników PP4AV: pomiar czy model?

Data: 2026-12-17. Maszyna: laptop (CPU, brak CUDA w ORT), **bez zmian w kodzie detektorów**.
Pliki pomiarów: `docs/pomiary/2026-12-17_laptop-cpu_*` (lista na końcu). Skrypty: `scripts/analiza_pp4av.py`,
`scripts/eksperyment_skala.py`, `scripts/visualize_eval.py`, `scripts/crops_missed.py`.

## Wniosek w jednym akapicie

Pomiar jest poprawny (ewaluator, konwersja, kolejność klas i położenie ramek sprawdzone, WIDER FACE daje 85,4%
dla twarzy ≥ 32 px). Niski wynik wynika z danych i detektora: **75% twarzy i 91% tablic w PP4AV ma wysokość
ramki poniżej 24 px** (w Paryżu 87% twarzy i 95% tablic), a detektory przy obecnym skalowaniu prawie nie widzą
obiektów poniżej ok. 24 px. Dane sugerują **(C) + (B)**, nie (A): zbiór nie jest reprezentatywny dla zadania
(obiekty zbyt małe), a detektor tablic i twarzy 12–24 px wyraźnie zyskuje na kafelkach 640×640 (czyli (B)).
Dodatkowo IoU 0,5 jest zbyt surowe dla małych ramek (patrz hipoteza H6).

## Zastrzeżenia metody (przeczytaj przed liczbami)

- **Próbka, nie pełny zbiór.** Pełny przebieg PP4AV na tym CPU trwa ok. 6 s/obraz (twarze + tablice, 1080p+),
  czyli kilka godzin. Kroki 4–5 liczone są na **stratyfikowanej próbce 280 obrazów** (do 40 na podfolder, obrazy z GT,
  najpierw z twarzą; ziarno 42; fisheye pominięty): 649 twarzy, 542 tablice. Liczności GT w koszykach (krok 4)
  i statystyki formatu (krok 1) są liczone na **pełnym** zbiorze. Recall w koszykach na próbce ma szeroki przedział
  (np. 7 tablic ≥ 48 px).
- Przebieg na profilu `gpu` (YuNet, YOLOv9-s 608, próg wejściowy 0,05) wykonany na **CPU** (`--device cpu`);
  to te same modele co na RTX. Kontrola zgodności z RTX: z rozkładu GT i recall w koszykach wychodzi dla twarzy
  w Paryżu ok. 10,5% (0,082 × 1 747 + 0,333 × 275 + 18 × ok. 0,3 ≈ 241 z 2 301), a RTX podał 10,1%; Szwajcaria 0% (próbka 31 twarzy) vs 1,9%.
- Próg ufności 0,5 i IoU 0,5 (protokół z dotychczasowych pomiarów), o ile nie napisano inaczej.

## Krok 0: ewaluator na sobie

`scripts/analiza_pp4av.py selftest`, cały zbiór (dev + test, bez fisheye), przez `evaluate()` oraz przez ścieżkę
JSONL (`--pred-jsonl`, zaokrąglenie 6 miejsc jak w `run_detectors.py`).

| Wejście wykryć | dev twarze | dev tablice | test twarze | test tablice |
|---|---:|---:|---:|---:|
| GT jako wykrycia (recall = precision) | 100% (1 090/1 090) | 100% (1 649/1 649) | 100% (2 507/2 507) | 100% (6 138/6 138) |
| GT jako JSONL (ścieżka z run_detectors) | 100% | 100% | 100% | 100% |
| GT przesunięte o 10% szerokości **obrazu** | 1,3% | 1,2% | 2,5% | 1,1% |
| GT przesunięte o 10% szerokości **ramki** | 100% | 100% | 100% | 100% (IoU 0,82 ≥ 0,5, zgodnie z oczekiwaniem) |
| GT z zamienionymi osiami (x↔y, w↔h) | 0% | 0,06% | 0% | 0,13% |

Resztki 1–2,5% przy przesunięciu o 10% obrazu to ramki przy krawędzi kadru (przycięte do kadru, więc przesunięte
mniej). **Hipoteza „błąd w ewaluatorze lub konwersji" odrzucona** (pierwszy test = 100%).

## Krok 1: format i konwersja per podfolder

Liczone z surowych `annotations/<podfolder>/*.txt` i nagłówków PNG (kontrola dekodera OpenCV na 10 obrazach na
podfolder: wymiary zgodne, 0 niezgodności). Wszystkie wartości w .txt mieszczą się w 0–1, poza 2 liniami
w `netherlands_day` (ramka wystaje poza kadr; po przycięciu jest pusta i konwersja pomija ją jako `pusta_ramka`).
Liczba GT po konwersji = liczba w .txt (poza tymi 2).

| podfolder | obrazy | wymiary (liczba) | GT kl. 0 | GT kl. 1 | mediana w×h kl. 0 [px] | mediana w×h kl. 1 [px] | udział szerszych niż wyższych kl. 0 / kl. 1 |
|---|---:|---|---:|---:|---|---|---|
| zurich | 50 | 2048×1024 (50) | 154 | 118 | 21,1×25,3 | 34,4×13,4 | 8% / 99% |
| strasbourg | 50 | 2048×1024 (50) | 207 | 82 | 20,9×25,2 | 48,5×15,2 | 18% / 100% |
| stuttgart | 69 | 2048×1024 (69) | 132 | 185 | 29,5×40,7 | 43,5×12,7 | 6% / 100% |
| switzerland | 372 | 1280×720 (372) | 52 | 449 | 13,9×17,6 | 27,9×9,4 | 25% / 100% |
| netherlands_day | 388 | 1920×1080 (388) | 753 | 498 | 17,3×20,4 | 39,8×11,8 | 15% / 99% |
| netherlands_night | 824 | 1280×720 (824) | 0 | 884 | n/d (brak twarzy) | 45,5×12,9 | n/d / 100% |
| paris | 1 450 | 1280×720 (1 450) | 2 301 | 5 571 | 14,9×16,7 | 27,3×9,3 | 19% / 99% |
| fisheye (poza dev/test) | 244 | 1280×966 (244) | 296 | 241 | 9,6×12,6 | 20,5×11,0 | 10% / 84% |

Wymiary: min = max = najczęstsze w każdym podfolderze (po jednym wymiarze na podfolder; globalnie 1280×720,
1920×1080, 2048×1024, fisheye 1280×966).

**Kolejność klas:** klasa 0 ma ramki wyższe niż szerokie (mediana w/h 0,75–0,88: twarze), klasa 1 szersze niż wyższe
(mediana w/h 3,1–3,8, 99–100% szerszych: tablice), we wszystkich podfolderach (fisheye też, 84%). **Hipoteza
„klasy 0/1 zamienione w którymś podfolderze" odrzucona.** Uwaga: `netherlands_night` nie ma żadnych twarzy.

## Krok 2: wizualizacja

`scripts/visualize_eval.py` (GT zielone, wykrycia ≥ 0,3 czerwone z pewnością, F = twarz, P = tablica), 60 obrazów
(po 10 z `netherlands_day`, `strasbourg`, `stuttgart` w dev oraz `paris`, `zurich`, `switzerland` w test) w
`data/samples/public/debug/` (poza repo). Obejrzałem po kilka z każdego podfolderu (Paryż, Stuttgart, Szwajcaria,
Zurych, Holandia dzień), nie wszystkie 60. Dodatkowo `scripts/crops_missed.py`: wycinki GT twarzy pominiętych
przez detektor (Szwajcaria 17, Paryż 11).

Co widać:
- GT leży dokładnie na twarzach i tablicach; **brak przesunięcia, złej skali i zamienionych osi** (wykrycia
  tablic pokrywają się z GT, mała przesunięta ramka by to zdradziła).
- Twarze i tablice są **bardzo małe** względem kadru (kamera samochodowa: przechodnie w oddali, tablice 9–15 px
  wysokości). W Paryżu większość GT to kilkunastopikselowe głowy w tłumie.
- Pominięte twarze to w praktyce **głowy w kasku i rozmyte** (Szwajcaria: rowerzyści w kaskach, 14 px, rozmycie ruchu)
  oraz **profile, tył głowy, twarze przesłonięte ręką i w półmroku** (Paryż). GT zawiera więc „głowy", nie tylko
  twarze frontalne, które YuNet widzi najlepiej. To też wymaganie anonimizacji, ale to nie jest zadanie czystej
  detekcji twarzy.
- Tablice: dla dużych (≥ 24 px) wykrycia pokrywają GT niemal zawsze; brakuje najmniejszych.
- Przy progu 0,3 zdarzają się pojedyncze czerwone fałszywe wykrycia (np. przy zaparkowanych skuterach w Zurychu).

## Krok 3: kontrola na zbiorze o znanym wyniku (WIDER FACE val)

200 obrazów (`run_detectors.py --dataset wider_face_val --limit 200`, ziarno 42), profil `gpu` na CPU, tylko YuNet,
GT bez ramek `invalid`, IoU 0,5. `docs/pomiary/2026-12-17_laptop-cpu_wider_face_val_kontrola_pomiaru.json`.

| próg | GT razem | recall (wszystkie) | GT wys. ≥ 32 px | **recall wys. ≥ 32 px** |
|---:|---:|---:|---:|---:|
| 0,5 | 1 965 | 49,5% | 759 | **85,4%** |
| 0,3 | 1 965 | 54,5% | 759 | 87,1% |
| 0,05 | 1 965 | 61,2% | 759 | 91,7% |

Recall wg wysokości przy progu 0,5: < 12 px 1,2% (408), 12–24 px 29,3% (564), 24–48 px 73,2% (544),
48–96 px 87,7% (253), > 96 px 93,4% (196).

**85,4% ≥ 80%: pomiar jest poprawny, a profil recall(rozmiar) YuNet jest zgodny z literaturą.** Co ważne, ten sam
detektor i ten sam ewaluator dają na WIDER tylko 49,5% dla wszystkich twarzy, bo połowa GT to twarze < 24 px.
To dokładnie ten mechanizm, który działa w PP4AV.

## Krok 4: rozkład po rozmiarze (wysokość ramki w px oryginału)

### 4a. Liczność GT w koszykach (pełny zbiór dev + test, bez fisheye)

| podfolder | typ | GT | < 12 | 12–24 | 24–48 | 48–96 | > 96 | GT < 24 px |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| netherlands_day | twarz | 751 | 14 | 437 | 255 | 44 | 1 | 60,1% |
| netherlands_day | tablica | 498 | 251 | 100 | 146 | 1 | 0 | 70,5% |
| netherlands_night | tablica | 884 | 344 | 365 | 175 | 0 | 0 | 80,2% |
| paris | twarz | 2 301 | 261 | 1 747 | 275 | 18 | 0 | **87,3%** |
| paris | tablica | 5 571 | 3 806 | 1 508 | 256 | 1 | 0 | **95,4%** |
| strasbourg | twarz | 207 | 4 | 91 | 93 | 19 | 0 | 45,9% |
| strasbourg | tablica | 82 | 30 | 31 | 19 | 2 | 0 | 74,4% |
| stuttgart | twarz | 132 | 1 | 28 | 52 | 41 | 10 | 22,0% |
| stuttgart | tablica | 185 | 92 | 47 | 43 | 3 | 0 | 75,1% |
| switzerland | twarz | 52 | 5 | 40 | 7 | 0 | 0 | 86,5% |
| switzerland | tablica | 449 | 335 | 103 | 11 | 0 | 0 | 97,6% |
| zurich | twarz | 154 | 7 | 64 | 64 | 19 | 0 | 46,1% |
| zurich | tablica | 118 | 54 | 41 | 19 | 3 | 1 | 80,5% |
| **razem** | **twarz** | **3 597** | 292 | 2 407 | 746 | 141 | 11 | **75,0%** |
| **razem** | **tablica** | **7 787** | 4 912 | 2 195 | 669 | 10 | 1 | **91,3%** |

(Test: 2 507 twarzy i 6 138 tablic; 77% obrazów testu to Paryż.) 63% tablic ma wysokość < 12 px.

### 4b. Recall w koszykach, obecne skalowanie (profil `gpu`, próg 0,5, IoU 0,5; próbka 280 obrazów)

Format: recall (liczba GT w próbce). `–` = brak GT.

| podfolder | typ | GT | < 12 | 12–24 | 24–48 | 48–96 | > 96 |
|---|---|---:|---|---|---|---|---|
| netherlands_day | twarz | 100 | 0% (2) | 34% (55) | 50% (34) | 38% (8) | 100% (1) |
| netherlands_day | tablica | 48 | 0% (23) | 29% (7) | 100% (17) | 100% (1) | – |
| netherlands_night | tablica | 56 | 6% (18) | 64% (28) | 100% (10) | – | – |
| paris | twarz | 75 | 0% (5) | 8% (61) | 33% (9) | – | – |
| paris | tablica | 151 | 7% (105) | 73% (41) | 60% (5) | – | – |
| strasbourg | twarz | 177 | 50% (4) | 48% (77) | 68% (78) | 72% (18) | – |
| strasbourg | tablica | 62 | 0% (24) | 41% (22) | 71% (14) | 100% (2) | – |
| stuttgart | twarz | 117 | 0% (1) | 22% (27) | 51% (43) | 84% (37) | 100% (9) |
| stuttgart | tablica | 94 | 0% (47) | 44% (25) | 91% (22) | – | – |
| switzerland | twarz | 31 | 0% (4) | 0% (23) | 0% (4) | – | – |
| switzerland | tablica | 42 | 0% (34) | 33% (6) | 100% (2) | – | – |
| zurich | twarz | 149 | 0% (6) | 14% (62) | 54% (63) | 61% (18) | – |
| zurich | tablica | 89 | 0% (42) | 37% (30) | 100% (13) | 100% (3) | 100% (1) |
| **razem** | **twarz** | 649 | 9% (22) | 25% (305) | 56% (231) | 72% (81) | 100% (10) |
| **razem** | **tablica** | 542 | 3% (293) | 52% (159) | 90% (83) | 100% (6) | 100% (1) |

Recall rośnie monotonicznie z rozmiarem w każdym podfolderze. Tablice ≥ 24 px: 91% (n = 90); twarze ≥ 48 px: 75% (n = 91).

## Krok 5: skala wejścia

### 5a. Obecne skalowanie (odczytane z kodu i modeli, nic nie zmieniano)

| Detektor | Co robi | Obraz 1280×720 | 1920×1080 | 2048×1024 |
|---|---|---|---|---|
| YuNet (`face_detection_yunet_2023mar.onnx`) | **stałe wejście 640×640** (sprawdzone w ONNX: `[1,3,640,640]`), letterbox; profil `gpu`: bez zmniejszania wstępnego (`max_detection_resolution` 2160), `dev`: wysokość ≤ 720 | skala 0,50, **bez kafelków** | globalnie 0,33 + kafelki 960 px (zakładka 20%) w skali 0,67 | globalnie 0,31 + kafelki 960 px w skali 0,67 |
| Tablice YOLOv9-s (`gpu`, wejście 608; `dev`: -t, 640) | letterbox do 608; kafelki dopiero od boku ≥ 2400 px, czyli **nigdy w PP4AV** | skala 0,475 | 0,317 | 0,297 |

Efekt: twarz 15 px w Paryżu (1280×720) trafia do sieci jako ok. 7 px; tablica 27×9 px jako ok. 13×4 px.
Kafelki dla twarzy włączają się od 1920 px, więc Paryż, Szwajcaria i `netherlands_night` (1280×720) w ogóle ich nie mają.

### 5b. Wejście YuNet 1280 i kafelki 640×640 z zakładką 25%

- **YuNet 1280 nie da się sprawdzić bez zmiany modelu:** plik ONNX ma stałe wejście 640×640 (ORT: „Expected: 640").
  Zastępnikiem są kafelki 640×640 w skali 1:1 (to samo, co by dało wejście 1280 dla kadru 1280×720 pocięte na kafelki).
- Konfiguracja `kafelki640` (tylko nadpisanie ustawień na czas przebiegu, bez zmian w kodzie): twarze i tablice
  zawsze w kafelkach 640×640, zakładka 25%, **oprócz** przebiegu globalnego. Ta sama próbka 280 obrazów, próg 0,5.

Recall dla obiektów ≥ 24 px i ≥ 48 px (wysokość) oraz dla wszystkich rozmiarów, próbka 280 obrazów:

| typ | IoU | rozmiar | (a) obecne skalowanie | (b) kafelki 640, zakładka 25% |
|---|---:|---|---:|---:|
| twarz | 0,5 | ≥ 24 px (n = 322) | 61,2% | 67,7% |
| twarz | 0,5 | ≥ 48 px (n = 91) | 74,7% | 75,8% |
| twarz | 0,5 | wszystkie (n = 649) | 42,4% | 54,1% |
| twarz | 0,3 | ≥ 24 px | 78,3% | 87,0% |
| twarz | 0,3 | ≥ 48 px | 87,9% | 92,3% |
| twarz | 0,3 | wszystkie | 53,5% | 73,2% |
| tablica | 0,5 | ≥ 24 px (n = 90) | 91,1% | 97,8% |
| tablica | 0,5 | ≥ 48 px (n = 7) | 100% | 100% |
| tablica | 0,5 | wszystkie (n = 542) | 31,9% | 79,2% |

Recall w koszykach z kafelkami (próg 0,5, IoU 0,5), dla porównania z 4b:

| typ | GT | < 12 | 12–24 | 24–48 | 48–96 | > 96 |
|---|---:|---|---|---|---|---|
| twarz (razem) | 649 | 27% (22) | 42% (305) | 64% (231) | 74% (81) | 90% (10) |
| tablica (razem) | 542 | 65% (293) | 94% (159) | 98% (83) | 100% (6) | 100% (1) |
| paris twarz | 75 | 80% (5) | 36% (61) | 44% (9) | – | – |
| paris tablica | 151 | 61% (105) | 93% (41) | 80% (5) | – | – |
| switzerland twarz | 31 | 25% (4) | 0% (23) | 50% (4) | – | – |
| switzerland tablica | 42 | 88% (34) | 83% (6) | 100% (2) | – | – |

Czas (CPU laptopa, twarze + tablice, średnio z wczytaniem PNG): obecne skalowanie 4,65 s/obraz (1 302 s na 280 obrazów),
kafelki 5,05 s/obraz (1 413 s). **To nie jest pomiar czasu**: oba przebiegi konkurowały o CPU z innymi zadaniami, więc różnica
jest niemiarodajna, a liczba przebiegów sieci z kafelkami rośnie kilkukrotnie (6–8 kafelków na obraz oprócz przebiegu globalnego).
Czas konfiguracji kafelkowej trzeba zmierzyć osobno na RTX.

## Hipotezy: potwierdzone lub odrzucone

| # | Hipoteza | Wynik | Dowód |
|---|---|---|---|
| H1 | Błąd w ewaluatorze (IoU, dopasowanie, agregacja) | **odrzucona** | krok 0: GT jako wykrycia = 100% w dev i test, także przez ścieżkę JSONL |
| H2 | Błąd konwersji (współrzędne, środek vs róg, osie, wymiary obrazów) | **odrzucona** | krok 0 (przesunięcie/zamiana osi niszczą wynik, więc test jest czuły), krok 1 (0–1, wymiary nagłówek = dekoder), krok 2 (GT na twarzach i tablicach) |
| H3 | Zamienione klasy 0/1 w którymś podfolderze | **odrzucona** | krok 1: kl. 1 szersza niż wyższa (99–100%) wszędzie, kl. 0 wyższa |
| H4 | Wykrycia przesunięte, źle skalowane albo z zamienionymi osiami | **odrzucona** | krok 2 (wizualnie), krok 3 (WIDER ≥ 32 px: 85,4% tym samym kodem) |
| H5 | Zbiór składa się głównie z obiektów mniejszych niż zakres detektora | **potwierdzona** | krok 4a: 75% twarzy i 91% tablic < 24 px; Paryż 87% / 95%; mediana twarzy w Paryżu 14,9×16,7 px |
| H6 | IoU 0,5 jest zbyt surowe dla małych ramek (styl ramek GT ≠ ramki YuNet) | **potwierdzona częściowo** | twarze ≥ 24 px: przy najlepszym wykryciu (próg 0,05) IoU ≥ 0,5 ma 72%, a IoU 0,3–0,5 kolejne 25% (97% ma jakieś trafienie ≥ 0,3); recall ≥ 24 px skacze z 61% do 78% przy IoU 0,3. Tablice bez tego efektu (99% ≥ 0,5). Pominięte głowy z profilu/kasku to osobny efekt |
| H7 | Skalowanie wejścia (stałe 640 dla YuNet, brak kafelków poniżej 1920 i 2400 px) obcina małe obiekty | **potwierdzona** | krok 5: kafelki 640 podnoszą recall tablic z 32% do 79% (< 12 px: 3% → 65%, 12–24 px: 52% → 94%), twarzy 12–24 px z 25% do 42% (IoU 0,5) / 31% do 62% (IoU 0,3) |
| H8 | Sam model YuNet jest słaby także dla dużych twarzy | **odrzucona** | WIDER: 85–93% dla ≥ 32/≥ 96 px; PP4AV ≥ 96 px: 100% (n = 10); ≥ 48 px nie rośnie z kafelkami, bo to już efekt H6 i głów nie-frontalnych |
| H9 | Niski próg 0,05 (50 539 wykryć, 27 na obraz) wskazuje na rozsypanie wykryć, nie na zły pomiar | **potwierdzona** | precision 1,7% przy 0,05 to skutek niskiego progu; na WIDER przy 0,05 jest 15 596 wykryć na 200 obrazów (78 na obraz), recall rośnie tylko z 49,5% do 61,2% |
| H10 | Dev i test różnią się (40,1% vs 11,5%) przez skład, nie przez błąd | **potwierdzona** | udział twarzy < 24 px: dev `stuttgart` 22%, `strasbourg` 46%, `netherlands_day` 60%; test `paris` 87%, `switzerland` 87%, `zurich` 46%; obrazy testu to w 77% Paryż |

## Które rozwiązanie sugerują dane

**Nie (A).** Ewaluator i konwersja są poprawne (kroki 0–3), więc nie ma czego naprawiać.

**(C) jest główną przyczyną niskich liczb dla twarzy**: zbiór składa się głównie z obiektów poniżej 24 px
(twarze 75%, tablice 91%), a obrazy testu w 77% z Paryża (12–24-pikselowe głowy w tłumie, w tym tył głowy, kask i rozmycie).
Dla zadania produktowego (reporter, wywiad, kadry z bliska) to nie jest reprezentatywne.
Zmiana protokołu: raportować recall **osobno dla obiektów ≥ 24 px** (i ≥ 48 px) obok recall ogółem, ewentualnie
minimalny rozmiar w `import_public_dataset.py --min-size-px`, oraz rozważyć **metrykę pokrycia** (jaka część GT jest
zakryta przez wykrycie) albo IoU 0,3 zamiast 0,5 dla małych ramek, bo do maskowania liczy się zakrycie, nie IoU.

**(B) także dane wspierają**, ale w ograniczonym zakresie: kafelki 640×640 z 25% zakładką podnoszą recall tablic
z 32% do 79% (≥ 24 px: 91% → 98%) i twarzy 12–24 px o kilkanaście do kilkudziesięciu punktów. Twarze ≥ 48 px
przy IoU 0,5 stoją w miejscu (75% → 76%), więc dalsze kafelki ich nie poprawią; tu wąskim gardłem są głowy
nie-frontalne i styl ramek (zmiana modelu na taki, który wykrywa głowy, albo trening na PP4AV).
Ewentualny następny krok to (B) dla tablic (kafelki), z pomiarem czasu na RTX i oceną kosztu (kafelki = 6–8 przebiegów sieci na obraz).

Kolejność ważności: **C (twarze) > B (tablice, twarze 12–24 px) > A (odrzucone)**. Nic w kodzie detektorów nie zostało
zmienione; propozycje zmian wymagają Twojej zgody.

## Poprawka `profil` w `eval_detections.py`

Przyczyna: `--profile` miało domyślnie `dev` i trafiało do pola `profil` niezależnie od faktycznego przebiegu
(`_meta` w JSONL miało `gpu`). Naprawa: w trybie `--pred-jsonl` profil bierze się z `_meta` pliku wyników
(`resolve_profile`); niezgodność z `--profile` daje ostrzeżenie, a wygrywa `_meta`. Bez `_meta` i bez flagi zapisuje się
`nieznany`, nigdy cichy `dev`. Dowód: testy `test_sweep_measurement_records_profile_from_meta_not_from_default_flag`
i `test_resolve_profile_prefers_meta_and_never_invents_dev` (w `tests/test_batch_detectors.py`). Pole `profil` w
`docs/pomiary/2026-12-16_rtx3060ti_pp4av_progi.json` poprawione z `dev` na `gpu` (zgodnie z `_meta` przebiegu RTX).

## Ograniczenia i czego nie sprawdzono

- Krok 4b i 5 na próbce 280 obrazów, a nie na pełnym zbiorze; małe liczności w niektórych koszykach (≥ 48 px: 91 twarzy, 7 tablic).
  Do zrobienia: pełny przebieg na RTX: `scripts/eksperyment_skala.py --per-group 1000 --face-first 1000` (obecnie nieuruchamiane).
- Brak pomiaru czasu na RTX dla konfiguracji kafelkowej.
- Krok 2: obejrzano część z 60 obrazów, nie wszystkie.
- Nie sprawdzono innego modelu twarzy (np. RetinaFace, SCRFD) ani detektora głów; to wariant (B), czeka na decyzję.
- Cityscapes/PP4AV: nie wiadomo, czy adnotacje są ręczne czy automatyczne (jak w `docs/zbior_testowy.md`); GT zawiera
  głowy nie-frontalne, co wskazuje na inną definicję „twarzy" niż u detektora.

## Pliki pomiarów (`docs/pomiary/`)

- `2026-12-17_laptop-cpu_pp4av_selftest_ewaluatora.json` (krok 0)
- `2026-12-17_laptop-cpu_pp4av_format_per_podfolder.json` (krok 1)
- `2026-12-17_laptop-cpu_wider_face_val_kontrola_pomiaru.json` (krok 3)
- `2026-12-17_laptop-cpu_pp4av_gt_koszyki_rozmiaru.json` (krok 4a, pełny zbiór)
- `2026-12-17_laptop-cpu_pp4av_skala_baseline_prog0.5_iou0.5.json`, `..._iou0.3.json` (krok 4b i 5a)
- `2026-12-17_laptop-cpu_pp4av_skala_kafelki640_prog0.5_iou0.5.json`, `..._iou0.3.json` (krok 5b)
- `2026-12-17_laptop-cpu_pp4av_baseline_diagnoza_iou_24px.json`, `..._kafelki640_diagnoza_iou_24px.json` (H6)
