# Nagrania prowadzącego

Analiza `data/samples/video1.mp4` i `data/samples/video2.mp4` z 2026-12-19. Pliki, klatki,
transkrypty i wyniki pipeline są poza repo (`data/samples/*`). Ten dokument nie zawiera treści
wypowiedzi, nazwisk ani innych danych osobowych.

Język nagrań: angielski. Profil pomiaru: `dev` (CPU). Zakres pipeline: `face`, `txt`, `audio`.
Detektory i progi bez zmian. Commit pomiaru: `11fee7e`.

## Metadane

| Cecha | video1 | video2 |
|---|---|---|
| Kontener | MP4 (`isom`) | MP4 (`isom`) |
| Kodek wideo | H.264 High, yuv420p | H.264 High, yuv420p |
| Rozdzielczość | 1920×1080 | 1920×1080 |
| FPS | stały, 29,97 (`30000/1001`) | stały, 29,97 (`30000/1001`) |
| Długość obrazu | 41,008 s (1228 klatek) | 138,505 s (4151 klatek) |
| Długość kontenera | 128,927 s | 138,610 s |
| Bitrate kontenera | ok. 1,37 Mb/s | ok. 2,34 Mb/s |
| Bitrate wideo | ok. 3,90 Mb/s | ok. 2,21 Mb/s |
| Audio | AAC LC, 44,1 kHz, 2 kanały, ok. 128 kb/s | AAC LC, 44,1 kHz, 2 kanały, ok. 128 kb/s |
| Długość audio | 128,927 s | 138,610 s |
| Rotacja | 0° | 0° |
| `validate_media` | przechodzi | przechodzi |
| Dekodowanie obrazu | błędy H.264 | bez błędów |

Oba pliki spełniają FR-01: MP4, H.264, czas kontenera poniżej 30 min, 1080p w zakresie 720p–4K.
Walidator bierze długość z kontenera i nie sprawdza rotacji, stałości FPS ani tego, czy obraz
da się zdekodować bez błędów.

### Nietypowe cechy video1

1. **Obraz kończy się po ok. 41 s, a dźwięk trwa ok. 129 s.** Kontener raportuje 128,9 s, więc
   walidacja przechodzi. Pipeline przetwarza ok. 41 s obrazu i ok. 129 s dźwięku; w wyniku obraz
   ma 40,9 s, a dźwięk 128,9 s.
2. **Uszkodzony strumień H.264.** `ffmpeg` zgłasza `Invalid NAL unit size` i brak obrazu w jednostce
   dostępu. Mimo to udało się odczytać 1228 klatek i przepuścić plik przez pipeline.

`video2` nie ma rotacji, zmiennego FPS ani rozjazdu długości ścieżek.

### Obejście bez zmiany wymagań

Wymagań FR-01 nie zmieniamy. Do dalszych prób można zrobić kopię obok oryginału, poza repo:

```powershell
ffmpeg -y -err_detect ignore_err -i data\samples\video1.mp4 -map 0:v:0 -map 0:a:0 -c:v libx264 -preset veryfast -crf 18 -pix_fmt yuv420p -r 30000/1001 -c:a aac -ar 44100 -ac 2 data\samples\public\debug\video1_repaired.mp4
```

Komenda powyżej nie była uruchamiana w tej sesji (pipeline przeszedł na oryginale). Ponowne
kodowanie może ograniczyć błędy dekodera, ale nie odtworzy brakujących ok. 88 s obrazu.
Jeśli pełny materiał ma mieć obraz przez cały czas dźwięku, potrzebny jest ponowny eksport
od prowadzącego. Gdy dodatkowy dźwięk jest zbędny, kopia z `-shortest` utnie ścieżkę do długości
obrazu; to zmienia materiał i wymaga zgody.

## Zawartość obrazu

Opis z arkusza co ok. 5 s. Bez identyfikowania osób.

**video1.** Nagranie telewizyjne ze studia. Zwykle 2–3 osoby w planie średnim i bliskim, układ
dzielony albo jedna osoba na tle nocnego miasta. W małych oknach widać dalsze plany z kilkoma
osobami. Dużo tekstu w kadrze: belki, paski, logo stacji. Tablic rejestracyjnych na arkusz nie
widać. Jest zwierzę w kadrze przy osobie w terenie.

**video2.** Montaż wielu ujęć: studio, wydarzenia w pomieszczeniu, plenery, grupy kilku osób,
zrzuty ekranu i mapa. Plany od bliskich do dalekich. Częste napisy, belki i logo. Na arkuszu
kontaktowym nie widać czytelnych tablic rejestracyjnych. W kilku kadrach są tłumy i osoby w tle.

Arkusze: `data/samples/public/debug/video1_contact.png`, `video2_contact.png`.

## Mowa

Whisper `base` (profil `dev`), język `en`, CPU. Transkrypty lokalnie w
`data/samples/public/debug/`. Poniżej tylko kategorie i liczby.

Detektor `find_pii` (to samo, czego używa pipeline):

| Nagranie | Słowa ASR | name | phone | email | address | pesel |
|---|---|---|---|---|---|---|
| video1 | 417 | 0 | 0 | 0 | 0 | 0 |
| video2 | 326 | 2 | 0 | 0 | 0 | 0 |

Ręczny przegląd transkryptu (bez zapisu treści): w video1 kilka wystąpień imion, w tym imiona
bez wielkiej litery; 0 numerów telefonu, 0 e-maili, 0 adresów. W video2 kilkanaście wystąpień
imion lub nazwisk; 0 numerów telefonu, 0 e-maili, 0 adresów. Nazwy miejsc i instytucji pominięto
w tych liczbach. Detektor nie łapie samego nazwiska ani imienia spoza krótkiej listy, więc recall
na tych nagraniach jest niski.

## Pipeline

Pomiary: `docs/pomiary/2026-12-19_laptop-cpu_video1.json` i `_video2.json`. Jeden przebieg na laptopie CPU.

| | video1 | video2 |
|---|---|---|
| validate / split / video / audio / mux (s) | 0,18 / 0,89 / 1662 / 41,7 / 4,44 | 1,09 / 6,30 / 4570 / 39,3 / 4,82 |
| razem | 1709 s | 4621 s |
| współczynnik do czasu kontenera | 13,3× | 33,3× |
| face / plate / text / speech_pii | 29 / 4 / 76 / 0 | 197 / 18 / 362 / 2 |
| warnings | brak | brak |
| rozmiar wyniku | 17 222 537 B | 56 854 703 B |

Brak `plates_inactive` i `txt_inactive`: wagi tablic i tekstu były dostępne. Profil `dev` ma
kafelki twarzy i tablic wyłączone, a detekcję na obrazie ograniczonym do 720 px wysokości.

Wyciszenia audio (video2): 270–1130 ms oraz 54 380–55 640 ms, typ `speech_pii`. video1: brak.

## Przegląd masek

`scripts/review_sheet.py` złożył arkusze `video1_review.png` i `video2_review.png` (poza repo):
do 24 klatek z wykryciami, oryginał obok wyniku, ziarno 42. W obu nagraniach każda próbka co
200 ms miała jakieś wykrycie wideo (zwykle tekst w kadrze), więc losowych klatek bez wykryć
nie było.

Na arkuszach twarze w planie bliskim są często zasłonięte. Tekst belek i napisów bywa nadal
czytelny. W grupach i w tle część twarzy zostaje bez maski. Detekcje tablic (4 i 18) na materiale
studyjnym bez widocznych tablic wyglądają na fałszywe alarmy; bez oznaczenia wzorcowego nie da
się tego policzyć.

## Ograniczenia

- Brak oznaczenia wzorcowego, więc nie ma recall/precision dla FR-03, FR-04, FR-05 ani WER dla FR-07.
- Walidator nie odrzuca pliku z uszkodzonym obrazem ani z obrazem krótszym niż dźwięk.
- Czas klatki w module wideo to `indeks / fps`, nie PTS.
- Kafelki w profilu `dev` są wyłączone; małe twarze w tle są trudniejsze.
- Detektor mowy PII jest regułowy i zależy od wielkości liter z Whispera.
- Pomiar jest pojedynczym przebiegiem na CPU, nie medianą i nie wynikiem z RTX.

## Pytania do prowadzącego

1. Czy jest oznaczenie wzorcowe (ramki twarzy, tablic, tekstu, przedziały danych w mowie)?
2. Które elementy mają być anonimizowane na tych nagraniach: wszystkie twarze, także w tle i na
   zdjęciach w kadrze, napisy, logo, nazwiska wypowiadane i widoczne w belkach?
3. Jaki próg skuteczności obowiązuje przy odbiorze tych dwóch plików, skoro cele projektu to
   twarze 97%, tablice 95%, tekst 95%, WER ≤ 10%?
4. Czy video1 ma celowo ok. 41 s obrazu przy ok. 129 s dźwięku, czy plik jest ucięty?
5. Czy wyjątek reportera dotyczy tych nagrań i czy będą zdjęcia reportera?
6. Czy osoby publiczne w materiale telewizyjnym mają być maskowane tak samo jak osoby prywatne?
