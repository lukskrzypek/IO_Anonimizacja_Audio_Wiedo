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
