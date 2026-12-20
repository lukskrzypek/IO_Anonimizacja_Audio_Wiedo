# Zbiór testowy

Oznaczenia ręczne służą do pomiaru detekcji (twarze, tablice, tekst, mowa).
Skuteczność z wymagań liczymy później tym zbiorem; sam opis formatu jeszcze jej nie podaje.
Skrypt `scripts/eval_detections.py` porównuje plik wykryć z plikiem oznaczeń.

Nagrania z osobami nie wchodzą do gita. W `.gitignore` są m.in. `*.mp4`, `*.mov` i `*.mp3`.
W repozytorium zostają tylko pliki JSON z oznaczeniami (`data/samples/annotations/`).
W polu `label` wpisuj rodzaj danych (`phone`, `name`), nigdy sam numer, nazwisko ani adres.

## Układ plików

| Co | Gdzie |
|---|---|
| Nagranie | `data/samples/<nazwa>.mp4` (albo `.mov`, `.mp3`) — tylko lokalnie |
| Oznaczenia | `data/samples/annotations/<nazwa>.json` |

Nazwa JSON jest nazwą nagrania bez rozszerzenia: `wywiad_01.mp4` → `annotations/wywiad_01.json`.

## Próbki syntetyczne

Z katalogu repozytorium:

```text
python scripts/make_samples.py --output data/samples
```

Powstają dwa pliki H.264 z cichą ścieżką dźwięku:

| Plik | Rozdzielczość | Domyślna długość |
|---|---|---|
| `sample_720p.mp4` | 1280×720 | 3 s |
| `sample_1080p.mp4` | 1920×1080 | 3 s |

Długość (`--duration`) musi być większa od 0 i nie większa niż 30 sekund. Liczba klatek (`--fps`) mieści się w zakresie 1–60. Obraz to plansza testowa FFmpeg, bez twarzy i tablic. Tymi plikami sprawdza się pipeline. Do pomiaru skuteczności potrzebne są prawdziwe nagrania i oznaczenia.

Czas generowania trafia do logu `perf` (`stage=make_sample`, szerokość, wysokość, długość). W logu nie ma ścieżki pliku.

## Jak dodać nagranie

1. Zostaw plik lokalnie w `data/samples/`. Nie dodawaj go do commita.
2. Materiał ma spełniać walidację projektu: MP4 lub MOV (H.264 albo H.265) albo MP3, długość do 30 minut, obraz 720p–4K. Innych plików nie oznaczamy jako części zbioru.
3. Obejrzyj nagranie i zapisz JSON opisany niżej. Jeden wpis to jeden obiekt w jednym odcinku czasu, w którym ramka prawie stoi w miejscu. Gdy twarz albo tablica wyraźnie się przesuwa, zakończ wpis i dodaj kolejny z nową ramką.
4. Dla samego dźwięku (wypowiedziane dane, zmiana głosu) ustaw `bbox` na `null` i podaj odcinek czasu.
5. Dopisz plik oznaczeń do gita. Nagrania nie.

Pusty zbiór oznaczeń (plansza albo kadr bez obiektów) to `"detections": []`.

## Format oznaczeń

Plik jest albo listą obiektów `Detection`, albo obiektem z polami `media` i `detections`.
Pola jednego wpisu są takie jak w `CONTRACTS.md` (sekcja 2) i w `Detection` z `src/core/types.py`.

```json
{
  "media": "wywiad_01.mp4",
  "detections": [
    {
      "id": "det_0001",
      "type": "face",
      "start_ms": 12000,
      "end_ms": 15400,
      "bbox": [0.31, 0.22, 0.08, 0.12],
      "track_id": 3,
      "confidence": 1.0,
      "label": null,
      "status": "manual"
    }
  ]
}
```

| Pole | Znaczenie |
|---|---|
| `id` | Niepusty identyfikator, unikalny w pliku. |
| `type` | `face`, `plate`, `text`, `speech_pii` albo `voice`. |
| `start_ms`, `end_ms` | Czas od początku materiału, w milisekundach. Koniec nie wcześniejszy niż początek. |
| `bbox` | `[x, y, w, h]` od 0 do 1, lewy górny róg i rozmiar względem kadru. Dla audio `null`. |
| `track_id` | Numer śladu albo `null`. Ewaluacja go nie używa. |
| `confidence` | Dla ręcznego oznaczenia wpisz `1.0`. |
| `label` | Rodzaj danych (`phone`, `pesel`, `email`, `name`) albo `null`. Bez treści danych. |
| `status` | Ręczny wpis: `manual`. Wykrycie automatyczne w pliku porównywanym: zwykle `auto`. |

`media` jest opcjonalne. Ewaluacja wypisuje z niego samą nazwę pliku, bez katalogów.

## Ewaluacja

Wykrycia zapisz w tym samym JSON (lista albo obiekt z `detections`). Porównanie jednego nagrania:

```text
python scripts/eval_detections.py data/samples/annotations/wywiad_01.json wykrycia.json --output reports/wywiad_01.md
```

Bez `--output` tabela idzie na standardowe wyjście. `--iou` zmienia próg (domyślnie 0,5, zakres (0, 1]).

Trafienie wymaga tego samego `type` i łączy się jeden do jednego (przy remisie wygrywa wyższe IoU):

- Obraz (obie ramki podane): odcinki czasu mają wspólne wnętrze, a IoU ramek jest co najmniej progiem. Samo zetknięcie końców odcinków nie wystarcza.
- Dźwięk (obie ramki `null`): IoU odcinków czasu jest co najmniej progiem. Chwila (`start_ms` = `end_ms`) leżąca wewnątrz drugiego odcinka liczy się jako IoU 1.
- Ramka tylko po jednej stronie: brak trafienia.

IoU ramki to pole części wspólnej podzielone przez pole sumy. Precision = trafienia / (trafienia + fałszywe wykrycia). Recall = trafienia / (trafienia + pominięte oznaczenia). Gdy mianownik jest zerem, w tabeli stoi 1 (nic fałszywego albo nic pominiętego); obok są liczniki.

Tabela ma kolumny: typ, oznaczenia, wykrycia, trafienia, fałszywe, pominięte, precision, recall. Wiersze są dla typów, które wystąpiły, oraz `razem`. Ułamki zapisujemy z kropką.
## Publiczne zbiory obrazów (A3.5)

Zbiory pobiera użytkownik (są duże); nic z nich nie trafia do gita. `scripts/import_public_dataset.py`
czyta adnotacje i nagłówki obrazów (rozmiar), **nie kopiuje obrazów** i zapisuje wynik do
`data/samples/public/converted/<zbiór>/` (poza repozytorium; skrypt odmawia zapisu w innym miejscu repo):

```text
python scripts/import_public_dataset.py --dataset pp4av data/samples/public/pp4av
python scripts/import_public_dataset.py --dataset wider_face_val data/samples/public/wider_face
python scripts/import_public_dataset.py --dataset textocr data/samples/public/textocr --limit 50
```

| Wynik | Zawartość |
|---|---|
| `index.json` | zbiór, ziarno, typy oceniane, liczności per split (obrazy i obiekty), pominięte, lista obrazów (`id`, `split`, `group`, ścieżka obrazu względem katalogu zbioru, rozmiar) |
| `annotations/<split>/<id>.json` | oznaczenie jednego obrazu w formacie z sekcji „Format oznaczeń”: `media` + `detections` |

Każdy obraz to 1-klatkowy klip: `start_ms` = 0, `end_ms` = 40, `confidence` = 1.0, `status` = `manual`,
`bbox` = `[x, y, w, h]` znormalizowane i przycięte do kadru. `label` bywa tylko `illegible` (TextOCR),
nigdy treść napisu.

Opcje: `--limit N` (mały podzbiór do debugowania: dzielony proporcjonalnie między splity, ziarno stałe,
zapis do `<zbiór>_limitN/`), `--seed` (domyślnie 42), `--test-fraction` (domyślnie 0,3),
`--min-size-px N` (pomija obiekty o krótszym boku poniżej N pikseli; domyślnie 0 = bez filtra),
`--output-dir`. Na końcu skrypt wypisuje liczbę obrazów i obiektów per split oraz liczby pominiętych
rekordów z powodem.

### PP4AV (`--dataset pp4av`)

- **Skąd:** Hugging Face, zbiór PP4AV (wg `PLAN_TYDZIEN3.md`: 3 447 obrazów z jadących aut w europejskich miastach,
  także nocą). Układ wczytany z plików użytkownika: `annotations/<podfolder>/<obraz>.txt` i
  `images/<podfolder>/<obraz>.png`; podfoldery: `fisheye`, `netherlands_day`, `netherlands_night`, `paris`,
  `strasbourg`, `stuttgart`, `switzerland`, `zurich`.
- **Licencja i warunki:** CC BY-NC-ND 4.0 (wg karty zbioru, podane przez właściciela projektu). **Niepotwierdzone**
  w pobranych plikach: archiwa `images.zip` i `annotations.zip` nie zawierają pliku licencji ani README.
  **Cityscapes:** część obrazów wygląda na klatki z Cityscapes (nazwy plików: `zurich_000002_000019_leftImg8bit`,
  miasta strasbourg/stuttgart/zurich); Cityscapes ma własne warunki użycia, status **niepotwierdzony**. Dane
  używamy wyłącznie lokalnie, do pomiaru, bez redystrybucji. Klauzula ND wyklucza publikowanie zmodyfikowanych
  wersji zbioru, więc zbiór, `converted/` (skonwertowane adnotacje) i wyniki pośrednie zostają poza repozytorium
  (`data/samples/` jest w `.gitignore`); do repo trafiają tylko zbiorcze liczby pomiarów.
- **Format adnotacji (sprawdzony na danych):** jedna linia na obiekt `klasa xc yc w h`, współrzędne znormalizowane,
  **środek ramki** (nie lewy górny róg: tylko 9 z 11 926 obiektów wychodzi poza kadr przy tej interpretacji, wobec
  199 przy interpretacji „lewy górny róg”). Klasa 0 = twarz, 1 = tablica (jak podał użytkownik). Pusty plik = obraz bez obiektów
  (193 takie pliki), zostaje jako obraz negatywny.
- **Podział (zatwierdzony, wariant A):** jednostką podziału jest grupa, a grupy powiązane z nazwy leżą po jednej stronie:
  `zurich`+`switzerland` = `zurich_switzerland`, `netherlands_day`+`netherlands_night` = `netherlands`. `test` = `paris` +
  `zurich_switzerland` (1 872 obrazy, 2 507 twarzy, 6 138 tablic); `dev` = `netherlands`, `strasbourg`, `stuttgart`
  (1 331 obrazów, 1 090 twarzy, 1 649 tablic). Uzasadnienie: dev i test nie dzielą powiązanych tras, a test ma dość twarzy
  i tablic do sensownych przedziałów (wcześniejszy podział automatyczny zostawiał 339 twarzy w teście). Zastrzeżenia: `paris`
  to ok. 77% obrazów testu, więc wynik testu to w dużej mierze wynik Paryża (dlatego raporty mają podgrupy); dHash nie wykrył
  par dev-test (patrz niżej), ale nie dowodzi niezależności tras. Pole `group` w indeksie to podfolder (do raportów podgrup),
  `split_group` to jednostka podziału. Własny wybór: `--test-groups a,b`; `--test-groups auto` = dawny dobór kosztowy.
- **Fisheye:** pomijany (244 obrazy), bo projekt nie używa takich kamer. `--include-fisheye` zapisuje go jako osobny
  split `fisheye`, raportowany osobno i poza dev/test.
- **Ograniczenia:** brak ruchu (pojedyncze klatki, brak śledzenia, brak rozmycia ruchem z wideo, kompresji RTSP);
  rozdzielczości różne (1280×720 i 2048×1024); tablice europejskie, nie polskie; twarze małe (przechodnie z jadącego auta),
  mało portretów reportera; dane z ulic, więc brak wnętrz i scen wywiadowych.
  Nie wiem, czy adnotacje są ręczne, czy generowane automatycznie (jeśli automatyczne, mogą pomijać obiekty).

### WIDER FACE, część walidacyjna (`--dataset wider_face_val`)

- **Skąd:** strona zbioru WIDER FACE (archiwa `WIDER_val.zip` i `wider_face_split.zip`). Układ: 
  `wider_face_split/wider_face_val_bbx_gt.txt` i `WIDER_val/images/<wydarzenie>/<plik>.jpg` (3 226 obrazów).
- **Licencja i warunki:** CC BY-NC-ND 4.0 (wg karty zbioru, podane przez właściciela projektu; tak samo w `docs/decyzje.md`).
  **Niepotwierdzone** w pobranych plikach: `wider_face_split/readme.txt` opisuje tylko format adnotacji, a
  `WIDER_val.zip` nie ma pliku licencji. Tylko do badań, lokalnie, bez redystrybucji; ND wyklucza publikowanie
  zmodyfikowanych wersji, więc skonwertowane adnotacje zostają poza repo. YuNet był trenowany na części treningowej
  WIDER FACE, a my używamy walidacyjnej.
- **Format adnotacji (z `readme.txt` w archiwum):** blok na obraz: nazwa pliku, liczba ramek, potem linie
  `x1 y1 w h blur expression illumination invalid occlusion pose` w **pikselach**. Obraz bez twarzy ma liczbę 0 i jedną
  linię samych zer (skrypt ją przeskakuje). Rozmiar obrazu czytany z nagłówka JPEG.
- **Konwersja:** ramki z `invalid = 1` są pomijane (jak w ocenie oficjalnej; 585), ramki o zerowej szerokości lub wysokości też (11).
  Atrybuty (rozmycie, okluzja, poza) nie są przenoszone.
- **Podział:** obraz po obrazie, losowo w stałym ziarnie 42 (obrazy są niezależnymi zdjęciami z jednego wydarzenia, ale nie klatkami wideo): 2 258 dev / 968 test.
- **Ograniczenia:** zdjęcia, nie wideo; wiele bardzo małych i zasłoniętych twarzy, których detektor wideo nie musi
  wykrywać, więc recall będzie zaniżony względem realnych nagrań (pomocny `--min-size-px`); twarze nieoznaczone w zbiorze
  liczą się jako fałszywe wykrycia, więc precision jest zaniżony; tylko twarze (detekcje innych typów są pomijane w ocenie).

### TextOCR, część walidacyjna (`--dataset textocr`)

- **Skąd:** strona TextOCR (plik `TextOCR_0.1_val.json` i archiwum `train_val_images.zip`).
- **Licencja i warunki:** CC BY 4.0 (wg karty zbioru, podane przez właściciela projektu; dotyczy adnotacji, wymaga
  atrybucji). **Niepotwierdzone** w pobranych plikach: pole `info` w `TextOCR_0.1_val.json` jest puste, a
  `train_val_images.zip` nie ma pliku licencji. Warunki samych obrazów (identyfikatory wyglądają na obrazy z Open Images)
  niepotwierdzone. Dane używamy lokalnie; skonwertowane adnotacje zostają poza repo.
- **Format adnotacji (sprawdzony na pliku):** JSON w stylu COCO-Text v2 z polami `imgs` (3 124 obrazy: `width`, `height`,
  `file_name`), `anns` (149 985 ramek: `bbox` = `[x, y, w, h]` w pikselach, `points` = 4 punkty wielokąta,
  `utf8_string` = treść) i `imgToAnns`. Rozmiary obrazów są w JSON, więc obrazy nie są otwierane.
  Uwaga: `file_name` w JSON to `train/<id>.jpg`, a w archiwum plik leży jako `train_images/<id>.jpg`; skrypt wskazuje
  `train_val_images.zip!train_images/<id>.jpg` albo rozpakowany `train_images/<id>.jpg`.
- **Konwersja:** używane jest `bbox`; gdy jest zerowy, ramka z `points`. Treść napisu nie jest zapisywana.
  Łańcuch `.` (42 183 ramek, 28% wszystkich) to tekst nieczytelny: zostaje jako ramka z `label = "illegible"`
  (to tekst do zasłonięcia); `--skip-illegible` je pomija.
- **Podział:** obraz po obrazie, losowo, ziarno 42: 2 187 dev / 937 test.
- **Ograniczenia:** zdjęcia scen (znaki, szyldy, okładki), brak ruchu i rozmycia ruchem, brak ekranów, nakładek i
  napisów w stylu telewizyjnym; teksty głównie angielskie, bez polskich; oceniany jest sam detektor bloków, a ramki
  TextOCR obejmują pojedyncze słowa, nie linie, więc IoU ≥ 0,5 bywa trudne dla detektora zwracającego bloki
  (zaniżony recall i precision względem realnej maski).

### Ewaluacja zbioru z podziałem na dev i test

Wykrycia zapisz jako `<katalog>/<id>.json` (albo `<katalog>/<split>/<id>.json`), po jednym pliku na obraz, w tym samym
formacie. Potem:

```text
python scripts/eval_detections.py --index data/samples/public/converted/pp4av/index.json --pred-dir wykrycia/pp4av --machine laptop-cpu --profile dev
```

Raport (liczność obrazów i obiektów, trafienia, fałszywe, pominięte, precision, recall dla IoU ≥ 0,5, osobno `dev`
i `test`) idzie na wyjście, a pomiar do `docs/pomiary/<data>_<maszyna>_<zbiór>_ewaluacja.json` i `.md`
(wiersz do `docs/pomiary/README.md` dopisz ręcznie; do `STATUS.md` wpisz tylko odnośnik i skrót).
Zasady: dopasowanie jest w obrębie obrazu; oceniane są tylko typy oznaczane w zbiorze (wykrycia pozostałych typów są
pomijane); obraz bez pliku wykryć liczy się jako brak wykryć i jest wykazany osobno. Dla indeksu z `--limit` pomiar
nie jest zapisywany (to podzbiór debugowy), chyba że `--force-measurement`. Strojenie progów rób na `dev`;
`test` użyj raz, na końcu.
### Niezależność dev/test: test dHash (2026-12-14)

`scripts/check_dataset_overlap.py` liczy dHash 8x8 (własna implementacja na OpenCV i numpy) dla 3 203 obrazów PP4AV
(bez fisheye) i 3 226 obrazów WIDER FACE val, i szuka par o odległości Hamminga ≤ 5. Raport:
`docs/pomiary/2026-12-14_laptop-cpu_pp4av_wider_duplikaty.json`.

- (a) PP4AV dev-test (obecny podział): **0 par**. Między żadnymi dwiema grupami PP4AV też nie ma par (macierz w raporcie),
  za to w obrębie grup jest 14 587 par (sąsiednie klatki), więc test wykrywa prawie identyczne klatki.
- (b) PP4AV – WIDER val: 9 par, wszystkie z udziałem dwóch obrazów WIDER (`13_Interview_..._513.jpg`, `0_Parade_..._247.jpg`)
  i ciemnych klatek (netherlands_night, switzerland), odległość 3–5. Obejrzałem parę netherlands_night/frame_037840 z
  obrazem z WIDER: to nie duplikat (noc na autostradzie kontra portret), więc to fałszywe pary dHash. Pozostałych par
  (switzerland, d = 5) nie oglądałem. Wniosek: brak dowodu na wspólne obrazy PP4AV i WIDER.
- Ograniczenie: dHash widzi tylko prawie identyczne kadry. Brak par nie dowodzi, że trasy w `zurich` i `switzerland`
  (albo `netherlands_day` i `netherlands_night`) są niezależne, więc grupy powiązane z nazwy zostają po jednej stronie podziału.

### Tryb wsadowy i strojenie progu (A3.5)

```text
python scripts/run_detectors.py --dataset pp4av --split all --detectors face,plate --device cpu --limit 100
python scripts/eval_detections.py --index data/samples/public/converted/pp4av/index.json --pred-jsonl <plik.jsonl> --machine laptop-cpu
```

`run_detectors.py` (flagi: `--index` albo `--dataset`, `--split dev|test|all`, `--limit N` proporcjonalnie i deterministycznie,
`--device cpu|cuda`, `--detectors`, `--min-conf` domyślnie 0,05, `--progress-every`, `--output`) ładuje modele raz, odrzuca atrapy
(brak cichych pustych wyników) i dopisuje do JSONL jeden wiersz na obraz: `id, split, ms, ms_by, detections[{type,bbox,confidence}]`
(pierwszy wiersz `_meta`: zbiór, profil, detektory, próg). Wznawianie: obrazy już obecne (także z błędem) są pomijane,
uciętą ostatnią linię skrypt odrzuca, a niezgodne `_meta` kończy się błędem. Uszkodzony obraz = wiersz z `error`, dalej bez przerywania.
Progi wejściowe detektorów są niskie tylko na czas przebiegu, logika detektorów się nie zmienia.

`eval_detections.py --pred-jsonl` robi tabelę próg → liczności, precision, recall, F1 (IoU ≥ 0,5) osobno dla `dev` i `test`, per typ.
Próg dla tabel podgrup (pole `group`, np. miasto, dzień/noc) jest wybierany **na `dev`** (maks. F1 na typ), nie na teście;
`--group-threshold face=0.5,plate=0.3` go nadpisuje. Oceniane są tylko obrazy obecne w JSONL. Pomiar zapisuje się do
`docs/pomiary/` tylko dla kompletnego przebiegu bez `--limit` (inaczej `--force-measurement`).

## Protokół pomiaru

Obowiązuje od 2026-12-18; wynika z `docs/analiza_pp4av.md`. Liczy go `scripts/eval_detections.py --protocol`
(z `--index` i `--pred-jsonl`), bez ponownej detekcji: wejściem są istniejące pliki JSONL z `run_detectors.py`.

```text
python scripts/eval_detections.py --protocol --index data/samples/public/converted/pp4av/index.json --pred-jsonl <plik.jsonl> --machine laptop-cpu --tag <opis> --min-height-px 24,48 --coverage-min 0.5
```

### Metryki

- **Recall i precision wg IoU** (jak dotąd, IoU ≥ 0,5, dopasowanie 1:1 na wszystkich obiektach obrazu).
- **Pokrycie** (`--coverage-min`, domyślnie 0,5): GT jest trafione, gdy suma wykryć tego samego typu zakrywa ≥ 50% jego
  pola (zakładki liczone raz). Dla maskowania liczy się zakrycie obiektu, nie IoU. Pokrycie ma tylko recall.
- **Rozmiar** = wysokość ramki w pikselach oryginału. Przekroje: `--min-height-px` (domyślnie 24 i 48; dla WIDER FACE
  dodaj 32) oraz koszyki < 12, 12–24, 24–48, 48–96, ≥ 96 px. Filtr rozmiaru działa przy zliczaniu: recall liczy GT
  w przekroju, precision wykrycia w przekroju (wg ich wysokości); pary IoU się nie zmieniają.
- Każda komórka metryka × rozmiar ma liczebność (trafienia/n) i **95% przedział ufności Wilsona**; `n/d (0)` oznacza
  pusty przekrój. Wynik idzie do JSON i tabeli Markdown w `docs/pomiary/` (`*_protokol_<opis>.json|.md`).
- **Fisheye jest wyłączony** z wyniku (grupa `fisheye` i split `fisheye` są pomijane, także z `--include-fisheye`).

### Co jest wynikiem głównym

| Typ | Wynik główny | Uzupełniający |
|---|---|---|
| twarz | **WIDER FACE val, wysokość ≥ 32 px** | PP4AV, wysokość ≥ 24 px (i ≥ 48 px) |
| tablica | **PP4AV, wysokość ≥ 24 px** | brak (WIDER nie ma tablic) |

**Wynik dla wszystkich rozmiarów jest zawsze podawany obok jako drugorzędny** (w tabelach wiersz „wszystkie rozmiary
(drugorzędny)”), z odwołaniem do `docs/analiza_pp4av.md`: w PP4AV **75% twarzy i 91% tablic ma wysokość poniżej 24 px**
(Paryż: 87% i 95%), a ten sam detektor na WIDER FACE daje 85,4% dla ≥ 32 px i 49,5% dla wszystkich rozmiarów.
Niski wynik „na wszystkich” opisuje skład zbioru, nie błąd pomiaru (krok 0–3 analizy).

### Uzasadnienie progu rozmiaru

- Zbiory publiczne (kamera samochodowa, tłum w oddali) mają głównie obiekty o kilkunastu pikselach; wymagania projektu
  (wywiad, reporter, kadry z bliska, 720p–4K) dotyczą obiektów większych. Wynik na obiektach, które w materiale
  docelowym prawie nie występują, zaniżałby ocenę i nie dałby się porównać z literaturą.
- 32 px dla twarzy to konwencja przy WIDER FACE (poniżej tego recall zależy od rozdzielczości wejścia sieci, nie od
  jakości detektora), więc wynik jest porównywalny z publikowanymi. 24 px dla tablic to próg, od którego w PP4AV
  detektor ma 91% (kafelki: 98%), a poniżej wynik rozstrzyga skala wejścia (analiza, krok 5).
- Pokrycie ≥ 50% jest uzupełnieniem IoU, bo styl ramek GT (głowy, kaski) różni się od ramek detektora (H6 w analizie).

**Założenie wymaga zatwierdzenia przez prowadzącego.** Progi 32/24 px, pokrycie 50% i wybór WIDER FACE jako wyniku
głównego dla twarzy to nasza propozycja, nie wymaganie klienta; cele skuteczności (twarze 97%, tablice 95%) nie
precyzują minimalnego rozmiaru obiektu. Do czasu zatwierdzenia w raportach podajemy oba wyniki (główny i drugorzędny),
a skuteczności z wymagań nie ogłaszamy jako osiągniętej ani nieosiągniętej.

### Wyniki na istniejących JSONL (2026-12-18, laptop-cpu, próg ufności 0,5, IoU 0,5, pokrycie 0,5)

Pełne tabele z przedziałami: `docs/pomiary/2026-12-18_laptop-cpu_*_protokol_*.md`. Recall (IoU) / pokrycie:

| Przebieg | typ | ≥ próg rozmiaru | wszystkie (drugorzędny) |
|---|---|---|---|
| WIDER val, 200 obrazów, profil `gpu` | twarz ≥ 32 px (główny) | 85,4% / 87,9% (n = 759) | 49,5% / 54,2% (n = 1 965) |
| PP4AV, próbka 280 obr., baseline `gpu` | twarz ≥ 24 px | 61,2% / 66,5% (n = 322) | 42,4% / 47,2% (n = 649) |
| PP4AV, próbka 280 obr., baseline `gpu` | tablica ≥ 24 px (główny) | 91,1% / 91,1% (n = 90) | 31,9% / 31,9% (n = 542) |
| PP4AV, próbka 280 obr., `kafelki640` | tablica ≥ 24 px (główny) | 97,8% / 97,8% (n = 90) | 79,2% / 80,4% (n = 542) |
| PP4AV, pełny zbiór dev+test, profil `dev` | twarz ≥ 24 px | 48,6% / 52,8% (n = 898) | 20,2% / 23,1% (n = 3 597) |
| PP4AV, pełny zbiór dev+test, profil `dev` | tablica ≥ 24 px (główny) | 88,1% / 88,2% (n = 680) | 26,8% / 26,9% (n = 7 787) |

Zastrzeżenia: WIDER to podzbiór 200 obrazów (ziarno 42), próbki PP4AV 280 obrazów mają szerokie przedziały w małych
przekrojach (np. tablice ≥ 48 px: n = 3–7); przebiegi `gpu` były liczone na CPU (te same modele co na RTX).
