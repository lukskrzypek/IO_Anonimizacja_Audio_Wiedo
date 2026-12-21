# Podsumowanie sesji pomiarowej RTX (2026-12-21)

Plik wygenerowany przez `scripts/rtx_podsumowanie.py` z wyników `rtx_session.py`; nie edytuj ręcznie.

## 1. Czynnik czasu rzeczywistego pipeline

Czynnik (RTF) = czas przetwarzania / czas próbki; ≤ 1 oznacza przetwarzanie szybsze niż czas rzeczywisty. Wąskie gardło: GPU-Util < 40% przy CPU > 80% to CPU, GPU-Util ≥ 40% to GPU.

| rozdzielczość | profil | RTF | 138 s → | 30 min → | GPU-Util śr/max | CPU śr/max | wąskie gardło | najdłuższy etap |
|---|---|---|---|---|---|---|---|---|
| 720p | gpu | 3.96 | 546 s | 7128 s | 26/51% | 49/100% | niejednoznaczne | video (74.3 s) |
| 1080p | gpu | 5.78 | 798 s | 10404 s | 23/77% | 32/100% | niejednoznaczne | video (108.8 s) |
| 4k | gpu | 15.03 | 2074 s | 27054 s | 25/53% | 25/100% | niejednoznaczne | video (296.6 s) |
| 720p | dev | 1.89 | 261 s | 3402 s | 1/10% | 78/100% | niejednoznaczne | video (25.4 s) |
| 1080p | dev | 2.29 | 316 s | 4122 s | 0/9% | 78/100% | niejednoznaczne | video (35.0 s) |
| 4k | dev | 8.25 | 1138 s | 14850 s | 0/6% | 74/100% | niejednoznaczne | video (154.5 s) |

## 2. Wykonalność RTSP

Wzór: opóźnienie ≈ **L + f·L + N**, gdzie L to długość fragmentu (s), f to czynnik czasu rzeczywistego pipeline dla profilu `gpu` (sekcja 1), a N to stały narzut wejścia i wyjścia RTSP (tu 0 s, parametr `--narzut-s`; nie jest mierzony w E3). Warunek stabilności kolejki: f ≤ 1, inaczej opóźnienie rośnie bez ograniczeń. Wymaganie: opóźnienie ≤ 15 s. Czynnik pochodzi z przetwarzania pliku, więc jest przybliżeniem dla strumienia (bez ruchu sieciowego i kodowania na żywo).

| rozdzielczość | RTF | f ≤ 1 | opóźnienie, fragment 2 s | opóźnienie, fragment 3 s | opóźnienie, fragment 4 s |
|---|---|---|---|---|---|
| 720p | 3.96 | NIE | niestabilne (f > 1) | niestabilne (f > 1) | niestabilne (f > 1) |
| 1080p | 5.78 | NIE | niestabilne (f > 1) | niestabilne (f > 1) | niestabilne (f > 1) |
| 4k | 15.03 | NIE | niestabilne (f > 1) | niestabilne (f > 1) | niestabilne (f > 1) |

## 3. Whisper: WER, czas i VRAM

| model | język | n | WER surowy | WER znorm. | ≤ 10% | RTF | VRAM szczyt |
|---|---|---|---|---|---|---|---|
| base | en | None | n/d | n/d | n/d | n/d | n/d |
| base | pl | None | n/d | n/d | n/d | n/d | n/d |
| large-v3 | en | None | n/d | n/d | n/d | n/d | n/d |
| large-v3 | pl | None | n/d | n/d | n/d | n/d | n/d |
| medium | en | None | n/d | n/d | n/d | n/d | n/d |
| medium | pl | None | n/d | n/d | n/d | n/d | n/d |
| small | en | None | n/d | n/d | n/d | n/d | n/d |
| small | pl | None | n/d | n/d | n/d | n/d | n/d |

## 4. VRAM razem i rekomendacja

Limit: 8192 MB (RTX 3060 Ti). Konfiguracja: YuNet, model tablic, detektor tekstu i Whisper `int8_float16`; „naraz” to dwa procesy (wideo i audio).

| Whisper | tryb | VRAM szczyt | mieści się w 8 GB |
|---|---|---|---|
| small | dwa procesy naraz | 2974 MB | tak |
| small | sekwencyjnie | 2172 MB | tak |
| medium | dwa procesy naraz | 3449 MB | tak |
| medium | sekwencyjnie | 2640 MB | tak |
| large-v3 | dwa procesy naraz | 4543 MB | tak |
| large-v3 | sekwencyjnie | 3699 MB | tak |

**Rekomendacja:**

- Whisper `small`: jednocześnie (dwa procesy mieszczą się w 8 GB).
- Whisper `medium`: jednocześnie (dwa procesy mieszczą się w 8 GB).
- Whisper `large-v3`: jednocześnie (dwa procesy mieszczą się w 8 GB).

## 5. Kafelki: ms na obraz

| konfiguracja | rozdzielczość | N | mediana ms | p95 ms | VRAM szczyt |
|---|---|---|---|---|---|
| baseline | 720p | 1 | 28.0 | 30.0 | 1513 MB |
| baseline | 720p | 3 | 28.7 | 32.9 | 1513 MB |
| baseline | 720p | 5 | 29.0 | 38.2 | 1518 MB |
| baseline | 720p | 10 | 29.7 | 38.3 | 1519 MB |
| baseline | 1080p | 1 | 30.4 | 46.1 | 1516 MB |
| baseline | 1080p | 3 | 30.0 | 36.1 | 1516 MB |
| baseline | 1080p | 5 | 30.1 | 39.1 | 1516 MB |
| baseline | 1080p | 10 | 29.7 | 35.2 | 1515 MB |
| baseline | 2160p | 1 | 30.4 | 41.7 | 1519 MB |
| baseline | 2160p | 3 | 31.0 | 39.7 | 1519 MB |
| baseline | 2160p | 5 | 30.4 | 33.7 | 1519 MB |
| baseline | 2160p | 10 | 31.8 | 35.5 | 1519 MB |
| profil | 720p | 1 | 206.6 | 227.4 | 1521 MB |
| profil | 720p | 3 | 34.4 | 248.9 | 1518 MB |
| profil | 720p | 5 | 30.8 | 217.1 | 1518 MB |
| profil | 720p | 10 | 29.1 | 202.9 | 1518 MB |
| profil | 1080p | 1 | 266.9 | 304.5 | 1514 MB |
| profil | 1080p | 3 | 31.6 | 289.7 | 1520 MB |
| profil | 1080p | 5 | 30.9 | 275.6 | 1522 MB |
| profil | 1080p | 10 | 30.1 | 272.9 | 1522 MB |
| profil | 2160p | 1 | 1235.9 | 1320.2 | 1522 MB |
| profil | 2160p | 3 | 31.5 | 1277.6 | 1522 MB |
| profil | 2160p | 5 | 31.3 | 1262.8 | 1521 MB |
| profil | 2160p | 10 | 31.0 | 1229.0 | 1515 MB |

Narzut kafelków (profil / baseline, mediana):

| rozdzielczość | N | profil/baseline |
|---|---|---|
| 720p | 1 | x7.38 |
| 720p | 3 | x1.20 |
| 720p | 5 | x1.06 |
| 720p | 10 | x0.98 |
| 1080p | 1 | x8.77 |
| 1080p | 3 | x1.05 |
| 1080p | 5 | x1.03 |
| 1080p | 10 | x1.01 |
| 2160p | 1 | x40.61 |
| 2160p | 3 | x1.02 |
| 2160p | 5 | x1.03 |
| 2160p | 10 | x0.97 |

## 6. Recall i precision (ewaluacja)

Wartość, liczebność (k/n) i 95% przedział Wilsona w nawiasie kwadratowym (w punktach procentowych). Recall IoU i precision IoU wg protokołu z `docs/zbior_testowy.md`; „pokrycie” to recall liczony pokryciem maski. Małe n daje szeroki przedział, więc wniosków nie wyciągamy z samych wartości punktowych.

| zbiór | scope | typ | kafelki | rozmiar | recall IoU | precision IoU | recall pokrycie |
|---|---|---|---|---|---|---|---|
| pp4av | dev | face | off | wszystkie rozmiary (drugorzędny) | 9.3% (101/1090) [7.7–11.1] | 57.1% (101/177) [49.7–64.1] | 10.6% (115/1090) [8.9–12.5] |
| pp4av | dev | face | off | wysokość ≥ 24 px | 19.6% (101/515) [16.4–23.3] | 57.1% (101/177) [49.7–64.1] | 21.7% (112/515) [18.4–25.5] |
| pp4av | dev | face | off | wysokość ≥ 48 px | 54.8% (63/115) [45.7–63.6] | 64.5% (49/76) [53.3–74.3] | 57.4% (66/115) [48.3–66.0] |
| pp4av | dev | face | off | < 12 px | 0.0% (0/19) [0.0–16.8] | n/d (n=0) | 0.0% (0/19) [0.0–16.8] |
| pp4av | dev | face | off | 12–24 px | 0.0% (0/556) [0.0–0.7] | n/d (n=0) | 0.5% (3/556) [0.2–1.6] |
| pp4av | dev | face | off | 24–48 px | 9.5% (38/400) [7.0–12.8] | 51.5% (52/101) [41.9–61.0] | 11.5% (46/400) [8.7–15.0] |
| pp4av | dev | face | off | 48–96 px | 51.9% (54/104) [42.4–61.3] | 67.7% (44/65) [55.6–77.8] | 54.8% (57/104) [45.2–64.0] |
| pp4av | dev | face | off | ≥ 96 px | 81.8% (9/11) [52.3–94.9] | 45.5% (5/11) [21.3–72.0] | 81.8% (9/11) [52.3–94.9] |
| pp4av | dev | plate | off | wszystkie rozmiary (drugorzędny) | 43.0% (709/1649) [40.6–45.4] | 99.4% (709/713) [98.6–99.8] | 43.1% (710/1649) [40.7–45.5] |
| pp4av | dev | plate | off | wysokość ≥ 24 px | 97.2% (378/389) [95.0–98.4] | 99.1% (466/470) [97.8–99.7] | 97.2% (378/389) [95.0–98.4] |
| pp4av | dev | plate | off | wysokość ≥ 48 px | 100.0% (6/6) [61.0–100.0] | 100.0% (10/10) [72.2–100.0] | 100.0% (6/6) [61.0–100.0] |
| pp4av | dev | plate | off | < 12 px | 2.6% (19/717) [1.7–4.1] | n/d (n=0) | 2.6% (19/717) [1.7–4.1] |
| pp4av | dev | plate | off | 12–24 px | 57.5% (312/543) [53.3–61.6] | 100.0% (243/243) [98.4–100.0] | 57.6% (313/543) [53.4–61.7] |
| pp4av | dev | plate | off | 24–48 px | 97.1% (372/383) [94.9–98.4] | 99.1% (456/460) [97.8–99.7] | 97.1% (372/383) [94.9–98.4] |
| pp4av | dev | plate | off | 48–96 px | 100.0% (6/6) [61.0–100.0] | 100.0% (10/10) [72.2–100.0] | 100.0% (6/6) [61.0–100.0] |
| pp4av | dev | plate | off | ≥ 96 px | n/d (n=0) | n/d (n=0) | n/d (n=0) |
| pp4av | test | face | off | wszystkie rozmiary (drugorzędny) | 9.7% (242/2507) [8.6–10.9] | 56.1% (242/431) [51.4–60.8] | 10.9% (274/2507) [9.8–12.2] |
| pp4av | test | face | off | wysokość ≥ 24 px | 32.6% (125/383) [28.1–37.5] | 42.0% (87/207) [35.5–48.8] | 34.5% (132/383) [29.9–39.4] |
| pp4av | test | face | off | wysokość ≥ 48 px | 40.5% (15/37) [26.3–56.5] | 21.4% (9/42) [11.7–35.9] | 40.5% (15/37) [26.3–56.5] |
| pp4av | test | face | off | < 12 px | 0.0% (0/273) [0.0–1.4] | n/d (n=0) | 0.7% (2/273) [0.2–2.6] |
| pp4av | test | face | off | 12–24 px | 6.3% (117/1851) [5.3–7.5] | 69.2% (155/224) [62.9–74.9] | 7.6% (140/1851) [6.4–8.9] |
| pp4av | test | face | off | 24–48 px | 31.8% (110/346) [27.1–36.9] | 47.3% (78/165) [39.8–54.9] | 33.8% (117/346) [29.0–39.0] |
| pp4av | test | face | off | 48–96 px | 40.5% (15/37) [26.3–56.5] | 30.0% (9/30) [16.7–47.9] | 40.5% (15/37) [26.3–56.5] |
| pp4av | test | face | off | ≥ 96 px | n/d (n=0) | 0.0% (0/12) [0.0–24.3] | n/d (n=0) |
| pp4av | test | plate | off | wszystkie rozmiary (drugorzędny) | 25.4% (1556/6138) [24.3–26.5] | 98.9% (1556/1574) [98.2–99.3] | 25.4% (1557/6138) [24.3–26.5] |
| pp4av | test | plate | off | wysokość ≥ 24 px | 79.7% (232/291) [74.7–83.9] | 96.0% (338/352) [93.4–97.6] | 79.7% (232/291) [74.7–83.9] |
| pp4av | test | plate | off | wysokość ≥ 48 px | 100.0% (5/5) [56.6–100.0] | 100.0% (7/7) [64.6–100.0] | 100.0% (5/5) [56.6–100.0] |
| pp4av | test | plate | off | < 12 px | 6.7% (283/4195) [6.0–7.5] | 100.0% (22/22) [85.1–100.0] | 6.7% (283/4195) [6.0–7.5] |
| pp4av | test | plate | off | 12–24 px | 63.0% (1041/1652) [60.7–65.3] | 99.7% (1196/1200) [99.1–99.9] | 63.1% (1042/1652) [60.7–65.4] |
| pp4av | test | plate | off | 24–48 px | 79.4% (227/286) [74.3–83.7] | 95.9% (331/345) [93.3–97.6] | 79.4% (227/286) [74.3–83.7] |
| pp4av | test | plate | off | 48–96 px | 100.0% (4/4) [51.0–100.0] | 100.0% (6/6) [61.0–100.0] | 100.0% (4/4) [51.0–100.0] |
| pp4av | test | plate | off | ≥ 96 px | 100.0% (1/1) [20.7–100.0] | 100.0% (1/1) [20.7–100.0] | 100.0% (1/1) [20.7–100.0] |
| pp4av | razem | face | off | wszystkie rozmiary (drugorzędny) | 9.5% (343/3597) [8.6–10.5] | 56.4% (343/608) [52.4–60.3] | 10.8% (389/3597) [9.8–11.9] |
| pp4av | razem | face | off | wysokość ≥ 24 px | 25.2% (226/898) [22.4–28.1] | 49.0% (188/384) [44.0–53.9] | 27.2% (244/898) [24.4–30.2] |
| pp4av | razem | face | off | wysokość ≥ 48 px | 51.3% (78/152) [43.4–59.1] | 49.2% (58/118) [40.3–58.1] | 53.3% (81/152) [45.4–61.0] |
| pp4av | razem | face | off | < 12 px | 0.0% (0/292) [0.0–1.3] | n/d (n=0) | 0.7% (2/292) [0.2–2.5] |
| pp4av | razem | face | off | 12–24 px | 4.9% (117/2407) [4.1–5.8] | 69.2% (155/224) [62.9–74.9] | 5.9% (143/2407) [5.1–7.0] |
| pp4av | razem | face | off | 24–48 px | 19.8% (148/746) [17.1–22.9] | 48.9% (130/266) [42.9–54.9] | 21.8% (163/746) [19.0–25.0] |
| pp4av | razem | face | off | 48–96 px | 48.9% (69/141) [40.8–57.1] | 55.8% (53/95) [45.8–65.4] | 51.1% (72/141) [42.9–59.2] |
| pp4av | razem | face | off | ≥ 96 px | 81.8% (9/11) [52.3–94.9] | 21.7% (5/23) [9.7–41.9] | 81.8% (9/11) [52.3–94.9] |
| pp4av | razem | plate | off | wszystkie rozmiary (drugorzędny) | 29.1% (2265/7787) [28.1–30.1] | 99.0% (2265/2287) [98.5–99.4] | 29.1% (2267/7787) [28.1–30.1] |
| pp4av | razem | plate | off | wysokość ≥ 24 px | 89.7% (610/680) [87.2–91.8] | 97.8% (804/822) [96.6–98.6] | 89.7% (610/680) [87.2–91.8] |
| pp4av | razem | plate | off | wysokość ≥ 48 px | 100.0% (11/11) [74.1–100.0] | 100.0% (17/17) [81.6–100.0] | 100.0% (11/11) [74.1–100.0] |
| pp4av | razem | plate | off | < 12 px | 6.1% (302/4912) [5.5–6.9] | 100.0% (22/22) [85.1–100.0] | 6.1% (302/4912) [5.5–6.9] |
| pp4av | razem | plate | off | 12–24 px | 61.6% (1353/2195) [59.6–63.7] | 99.7% (1439/1443) [99.3–99.9] | 61.7% (1355/2195) [59.7–63.7] |
| pp4av | razem | plate | off | 24–48 px | 89.5% (599/669) [87.0–91.6] | 97.8% (787/805) [96.5–98.6] | 89.5% (599/669) [87.0–91.6] |
| pp4av | razem | plate | off | 48–96 px | 100.0% (10/10) [72.2–100.0] | 100.0% (16/16) [80.6–100.0] | 100.0% (10/10) [72.2–100.0] |
| pp4av | razem | plate | off | ≥ 96 px | 100.0% (1/1) [20.7–100.0] | 100.0% (1/1) [20.7–100.0] | 100.0% (1/1) [20.7–100.0] |
| pp4av | dev | face | profile | wszystkie rozmiary (drugorzędny) | 15.3% (167/1090) [13.3–17.6] | 49.1% (167/340) [43.8–54.4] | 16.9% (184/1090) [14.8–19.2] |
| pp4av | dev | face | profile | wysokość ≥ 24 px | 26.0% (134/515) [22.4–30.0] | 53.9% (130/241) [47.6–60.1] | 28.0% (144/515) [24.3–32.0] |
| pp4av | dev | face | profile | wysokość ≥ 48 px | 60.0% (69/115) [50.9–68.5] | 51.0% (53/104) [41.5–60.4] | 61.7% (71/115) [52.6–70.1] |
| pp4av | dev | face | profile | < 12 px | 5.3% (1/19) [0.9–24.6] | 19.4% (6/31) [9.2–36.3] | 5.3% (1/19) [0.9–24.6] |
| pp4av | dev | face | profile | 12–24 px | 5.8% (32/556) [4.1–8.0] | 45.6% (31/68) [34.3–57.3] | 7.0% (39/556) [5.2–9.4] |
| pp4av | dev | face | profile | 24–48 px | 16.2% (65/400) [13.0–20.2] | 56.2% (77/137) [47.8–64.2] | 18.2% (73/400) [14.8–22.3] |
| pp4av | dev | face | profile | 48–96 px | 56.7% (59/104) [47.1–65.8] | 51.1% (47/92) [41.0–61.1] | 58.7% (61/104) [49.0–67.6] |
| pp4av | dev | face | profile | ≥ 96 px | 90.9% (10/11) [62.3–98.4] | 50.0% (6/12) [25.4–74.6] | 90.9% (10/11) [62.3–98.4] |
| pp4av | dev | plate | profile | wszystkie rozmiary (drugorzędny) | 68.9% (1136/1649) [66.6–71.1] | 90.4% (1136/1257) [88.6–91.9] | 70.3% (1160/1649) [68.1–72.5] |
| pp4av | dev | plate | profile | wysokość ≥ 24 px | 98.5% (383/389) [96.7–99.3] | 91.4% (491/537) [88.8–93.5] | 98.5% (383/389) [96.7–99.3] |
| pp4av | dev | plate | profile | wysokość ≥ 48 px | 100.0% (6/6) [61.0–100.0] | 55.4% (31/56) [42.4–67.6] | 100.0% (6/6) [61.0–100.0] |
| pp4av | dev | plate | profile | < 12 px | 42.8% (307/717) [39.2–46.5] | 84.8% (139/164) [78.5–89.5] | 45.3% (325/717) [41.7–49.0] |
| pp4av | dev | plate | profile | 12–24 px | 82.1% (446/543) [78.7–85.1] | 91.0% (506/556) [88.3–93.1] | 83.2% (452/543) [79.9–86.1] |
| pp4av | dev | plate | profile | 24–48 px | 98.4% (377/383) [96.6–99.3] | 95.6% (460/481) [93.4–97.1] | 98.4% (377/383) [96.6–99.3] |
| pp4av | dev | plate | profile | 48–96 px | 100.0% (6/6) [61.0–100.0] | 59.6% (31/52) [46.1–71.8] | 100.0% (6/6) [61.0–100.0] |
| pp4av | dev | plate | profile | ≥ 96 px | n/d (n=0) | 0.0% (0/4) [0.0–49.0] | n/d (n=0) |
| pp4av | test | face | profile | wszystkie rozmiary (drugorzędny) | 20.0% (501/2507) [18.5–21.6] | 42.1% (501/1191) [39.3–44.9] | 22.2% (556/2507) [20.6–23.8] |
| pp4av | test | face | profile | wysokość ≥ 24 px | 39.4% (151/383) [34.7–44.4] | 36.9% (93/252) [31.2–43.0] | 41.3% (158/383) [36.4–46.2] |
| pp4av | test | face | profile | wysokość ≥ 48 px | 45.9% (17/37) [31.0–61.6] | 18.9% (10/53) [10.6–31.4] | 45.9% (17/37) [31.0–61.6] |
| pp4av | test | face | profile | < 12 px | 15.8% (43/273) [11.9–20.5] | 25.0% (67/268) [20.2–30.5] | 18.7% (51/273) [14.5–23.7] |
| pp4av | test | face | profile | 12–24 px | 16.6% (307/1851) [15.0–18.3] | 50.8% (341/671) [47.0–54.6] | 18.7% (347/1851) [17.0–20.6] |
| pp4av | test | face | profile | 24–48 px | 38.7% (134/346) [33.7–44.0] | 41.7% (83/199) [35.1–48.7] | 40.8% (141/346) [35.7–46.0] |
| pp4av | test | face | profile | 48–96 px | 45.9% (17/37) [31.0–61.6] | 27.8% (10/36) [15.8–44.0] | 45.9% (17/37) [31.0–61.6] |
| pp4av | test | face | profile | ≥ 96 px | n/d (n=0) | 0.0% (0/17) [0.0–18.4] | n/d (n=0) |
| pp4av | test | plate | profile | wszystkie rozmiary (drugorzędny) | 53.6% (3288/6138) [52.3–54.8] | 95.4% (3288/3447) [94.6–96.0] | 54.2% (3326/6138) [52.9–55.4] |
| pp4av | test | plate | profile | wysokość ≥ 24 px | 88.7% (258/291) [84.5–91.8] | 93.2% (439/471) [90.6–95.1] | 89.0% (259/291) [84.9–92.1] |
| pp4av | test | plate | profile | wysokość ≥ 48 px | 100.0% (5/5) [56.6–100.0] | 64.3% (9/14) [38.8–83.7] | 100.0% (5/5) [56.6–100.0] |
| pp4av | test | plate | profile | < 12 px | 39.5% (1659/4195) [38.1–41.0] | 95.7% (831/868) [94.2–96.9] | 40.4% (1694/4195) [38.9–41.9] |
| pp4av | test | plate | profile | 12–24 px | 83.0% (1371/1652) [81.1–84.7] | 95.7% (2018/2108) [94.8–96.5] | 83.1% (1373/1652) [81.2–84.8] |
| pp4av | test | plate | profile | 24–48 px | 88.5% (253/286) [84.2–91.7] | 94.1% (430/457) [91.5–95.9] | 88.8% (254/286) [84.6–92.0] |
| pp4av | test | plate | profile | 48–96 px | 100.0% (4/4) [51.0–100.0] | 72.7% (8/11) [43.4–90.3] | 100.0% (4/4) [51.0–100.0] |
| pp4av | test | plate | profile | ≥ 96 px | 100.0% (1/1) [20.7–100.0] | 33.3% (1/3) [6.1–79.2] | 100.0% (1/1) [20.7–100.0] |
| pp4av | razem | face | profile | wszystkie rozmiary (drugorzędny) | 18.6% (668/3597) [17.3–19.9] | 43.6% (668/1531) [41.2–46.1] | 20.6% (740/3597) [19.3–21.9] |
| pp4av | razem | face | profile | wysokość ≥ 24 px | 31.7% (285/898) [28.8–34.9] | 45.2% (223/493) [40.9–49.6] | 33.6% (302/898) [30.6–36.8] |
| pp4av | razem | face | profile | wysokość ≥ 48 px | 56.6% (86/152) [48.6–64.2] | 40.1% (63/157) [32.8–47.9] | 57.9% (88/152) [49.9–65.5] |
| pp4av | razem | face | profile | < 12 px | 15.1% (44/292) [11.4–19.6] | 24.4% (73/299) [19.9–29.6] | 17.8% (52/292) [13.8–22.6] |
| pp4av | razem | face | profile | 12–24 px | 14.1% (339/2407) [12.8–15.5] | 50.3% (372/739) [46.7–53.9] | 16.0% (386/2407) [14.6–17.6] |
| pp4av | razem | face | profile | 24–48 px | 26.7% (199/746) [23.6–30.0] | 47.6% (160/336) [42.3–53.0] | 28.7% (214/746) [25.6–32.0] |
| pp4av | razem | face | profile | 48–96 px | 53.9% (76/141) [45.7–61.9] | 44.5% (57/128) [36.2–53.2] | 55.3% (78/141) [47.1–63.3] |
| pp4av | razem | face | profile | ≥ 96 px | 90.9% (10/11) [62.3–98.4] | 20.7% (6/29) [9.8–38.4] | 90.9% (10/11) [62.3–98.4] |
| pp4av | razem | plate | profile | wszystkie rozmiary (drugorzędny) | 56.8% (4424/7787) [55.7–57.9] | 94.0% (4424/4704) [93.3–94.7] | 57.6% (4486/7787) [56.5–58.7] |
| pp4av | razem | plate | profile | wysokość ≥ 24 px | 94.3% (641/680) [92.3–95.8] | 92.3% (930/1008) [90.4–93.8] | 94.4% (642/680) [92.4–95.9] |
| pp4av | razem | plate | profile | wysokość ≥ 48 px | 100.0% (11/11) [74.1–100.0] | 57.1% (40/70) [45.5–68.1] | 100.0% (11/11) [74.1–100.0] |
| pp4av | razem | plate | profile | < 12 px | 40.0% (1966/4912) [38.7–41.4] | 94.0% (970/1032) [92.4–95.3] | 41.1% (2019/4912) [39.7–42.5] |
| pp4av | razem | plate | profile | 12–24 px | 82.8% (1817/2195) [81.1–84.3] | 94.7% (2524/2664) [93.8–95.5] | 83.1% (1825/2195) [81.5–84.7] |
| pp4av | razem | plate | profile | 24–48 px | 94.2% (630/669) [92.1–95.7] | 94.9% (890/938) [93.3–96.1] | 94.3% (631/669) [92.3–95.8] |
| pp4av | razem | plate | profile | 48–96 px | 100.0% (10/10) [72.2–100.0] | 61.9% (39/63) [49.6–72.9] | 100.0% (10/10) [72.2–100.0] |
| pp4av | razem | plate | profile | ≥ 96 px | 100.0% (1/1) [20.7–100.0] | 14.3% (1/7) [2.6–51.3] | 100.0% (1/1) [20.7–100.0] |
| wider_face_val | dev | face | off | wszystkie rozmiary (drugorzędny) | 42.1% (12100/28747) [41.5–42.7] | 78.1% (12100/15499) [77.4–78.7] | 47.7% (13701/28747) [47.1–48.2] |
| wider_face_val | dev | face | off | wysokość ≥ 24 px | 77.0% (9078/11795) [76.2–77.7] | 85.2% (9133/10714) [84.6–85.9] | 80.8% (9536/11795) [80.1–81.5] |
| wider_face_val | dev | face | off | wysokość ≥ 32 px | 82.0% (7183/8756) [81.2–82.8] | 88.3% (7321/8294) [87.6–88.9] | 85.1% (7455/8756) [84.4–85.9] |
| wider_face_val | dev | face | off | wysokość ≥ 48 px | 86.7% (4676/5394) [85.8–87.6] | 90.5% (4696/5187) [89.7–91.3] | 89.0% (4798/5394) [88.1–89.8] |
| wider_face_val | dev | face | off | < 12 px | 1.1% (92/8145) [0.9–1.4] | 38.7% (12/31) [23.7–56.2] | 4.2% (342/8145) [3.8–4.7] |
| wider_face_val | dev | face | off | 12–24 px | 33.3% (2930/8807) [32.3–34.3] | 62.2% (2955/4754) [60.8–63.5] | 43.4% (3823/8807) [42.4–44.4] |
| wider_face_val | dev | face | off | 24–48 px | 68.8% (4402/6401) [67.6–69.9] | 80.3% (4437/5527) [79.2–81.3] | 74.0% (4738/6401) [72.9–75.1] |
| wider_face_val | dev | face | off | 48–96 px | 83.4% (2888/3461) [82.2–84.6] | 89.2% (2958/3315) [88.1–90.2] | 86.4% (2991/3461) [85.2–87.5] |
| wider_face_val | dev | face | off | ≥ 96 px | 92.5% (1788/1933) [91.2–93.6] | 92.8% (1738/1872) [91.6–93.9] | 93.5% (1807/1933) [92.3–94.5] |
| wider_face_val | test | face | off | wszystkie rozmiary (drugorzędny) | 48.3% (5007/10365) [47.3–49.3] | 78.1% (5007/6411) [77.1–79.1] | 55.2% (5717/10365) [54.2–56.1] |
| wider_face_val | test | face | off | wysokość ≥ 24 px | 80.4% (3924/4881) [79.3–81.5] | 85.8% (3936/4585) [84.8–86.8] | 84.2% (4108/4881) [83.1–85.2] |
| wider_face_val | test | face | off | wysokość ≥ 32 px | 85.0% (3171/3730) [83.8–86.1] | 89.0% (3213/3610) [87.9–90.0] | 88.0% (3284/3730) [87.0–89.0] |
| wider_face_val | test | face | off | wysokość ≥ 48 px | 88.4% (1972/2230) [87.0–89.7] | 91.7% (2026/2209) [90.5–92.8] | 90.7% (2023/2230) [89.4–91.9] |
| wider_face_val | test | face | off | < 12 px | 1.6% (34/2155) [1.1–2.2] | 27.3% (3/11) [9.7–56.6] | 7.7% (165/2155) [6.6–8.9] |
| wider_face_val | test | face | off | 12–24 px | 31.5% (1049/3329) [30.0–33.1] | 58.8% (1068/1815) [56.6–61.1] | 43.4% (1444/3329) [41.7–45.1] |
| wider_face_val | test | face | off | 24–48 px | 73.6% (1952/2651) [71.9–75.3] | 80.4% (1910/2376) [78.7–81.9] | 78.6% (2085/2651) [77.0–80.2] |
| wider_face_val | test | face | off | 48–96 px | 84.9% (1100/1296) [82.8–86.7] | 89.8% (1192/1328) [88.0–91.3] | 88.3% (1144/1296) [86.4–89.9] |
| wider_face_val | test | face | off | ≥ 96 px | 93.4% (872/934) [91.6–94.8] | 94.7% (834/881) [93.0–96.0] | 94.1% (879/934) [92.4–95.4] |
| wider_face_val | razem | face | off | wszystkie rozmiary (drugorzędny) | 43.7% (17107/39112) [43.2–44.2] | 78.1% (17107/21910) [77.5–78.6] | 49.6% (19418/39112) [49.2–50.1] |
| wider_face_val | razem | face | off | wysokość ≥ 24 px | 78.0% (13002/16676) [77.3–78.6] | 85.4% (13069/15299) [84.9–86.0] | 81.8% (13644/16676) [81.2–82.4] |
| wider_face_val | razem | face | off | wysokość ≥ 32 px | 82.9% (10354/12486) [82.3–83.6] | 88.5% (10534/11904) [87.9–89.1] | 86.0% (10739/12486) [85.4–86.6] |
| wider_face_val | razem | face | off | wysokość ≥ 48 px | 87.2% (6648/7624) [86.4–87.9] | 90.9% (6722/7396) [90.2–91.5] | 89.5% (6821/7624) [88.8–90.1] |
| wider_face_val | razem | face | off | < 12 px | 1.2% (126/10300) [1.0–1.5] | 35.7% (15/42) [23.0–50.8] | 4.9% (507/10300) [4.5–5.4] |
| wider_face_val | razem | face | off | 12–24 px | 32.8% (3979/12136) [32.0–33.6] | 61.2% (4023/6569) [60.1–62.4] | 43.4% (5267/12136) [42.5–44.3] |
| wider_face_val | razem | face | off | 24–48 px | 70.2% (6354/9052) [69.2–71.1] | 80.3% (6347/7903) [79.4–81.2] | 75.4% (6823/9052) [74.5–76.3] |
| wider_face_val | razem | face | off | 48–96 px | 83.8% (3988/4757) [82.8–84.9] | 89.4% (4150/4643) [88.5–90.2] | 86.9% (4135/4757) [85.9–87.9] |
| wider_face_val | razem | face | off | ≥ 96 px | 92.8% (2660/2867) [91.8–93.7] | 93.4% (2572/2753) [92.4–94.3] | 93.7% (2686/2867) [92.7–94.5] |
| wider_face_val | dev | face | profile | wszystkie rozmiary (drugorzędny) | 42.1% (12100/28747) [41.5–42.7] | 78.1% (12100/15499) [77.4–78.7] | 47.7% (13701/28747) [47.1–48.2] |
| wider_face_val | dev | face | profile | wysokość ≥ 24 px | 77.0% (9078/11795) [76.2–77.7] | 85.2% (9133/10714) [84.6–85.9] | 80.8% (9536/11795) [80.1–81.5] |
| wider_face_val | dev | face | profile | wysokość ≥ 32 px | 82.0% (7183/8756) [81.2–82.8] | 88.3% (7321/8294) [87.6–88.9] | 85.1% (7455/8756) [84.4–85.9] |
| wider_face_val | dev | face | profile | wysokość ≥ 48 px | 86.7% (4676/5394) [85.8–87.6] | 90.5% (4696/5187) [89.7–91.3] | 89.0% (4798/5394) [88.1–89.8] |
| wider_face_val | dev | face | profile | < 12 px | 1.1% (92/8145) [0.9–1.4] | 38.7% (12/31) [23.7–56.2] | 4.2% (342/8145) [3.8–4.7] |
| wider_face_val | dev | face | profile | 12–24 px | 33.3% (2930/8807) [32.3–34.3] | 62.2% (2955/4754) [60.8–63.5] | 43.4% (3823/8807) [42.4–44.4] |
| wider_face_val | dev | face | profile | 24–48 px | 68.8% (4402/6401) [67.6–69.9] | 80.3% (4437/5527) [79.2–81.3] | 74.0% (4738/6401) [72.9–75.1] |
| wider_face_val | dev | face | profile | 48–96 px | 83.4% (2888/3461) [82.2–84.6] | 89.2% (2958/3315) [88.1–90.2] | 86.4% (2991/3461) [85.2–87.5] |
| wider_face_val | dev | face | profile | ≥ 96 px | 92.5% (1788/1933) [91.2–93.6] | 92.8% (1738/1872) [91.6–93.9] | 93.5% (1807/1933) [92.3–94.5] |
| wider_face_val | test | face | profile | wszystkie rozmiary (drugorzędny) | 48.3% (5007/10365) [47.3–49.3] | 78.1% (5007/6411) [77.1–79.1] | 55.2% (5717/10365) [54.2–56.1] |
| wider_face_val | test | face | profile | wysokość ≥ 24 px | 80.4% (3924/4881) [79.3–81.5] | 85.8% (3936/4585) [84.8–86.8] | 84.2% (4108/4881) [83.1–85.2] |
| wider_face_val | test | face | profile | wysokość ≥ 32 px | 85.0% (3171/3730) [83.8–86.1] | 89.0% (3213/3610) [87.9–90.0] | 88.0% (3284/3730) [87.0–89.0] |
| wider_face_val | test | face | profile | wysokość ≥ 48 px | 88.4% (1972/2230) [87.0–89.7] | 91.7% (2026/2209) [90.5–92.8] | 90.7% (2023/2230) [89.4–91.9] |
| wider_face_val | test | face | profile | < 12 px | 1.6% (34/2155) [1.1–2.2] | 27.3% (3/11) [9.7–56.6] | 7.7% (165/2155) [6.6–8.9] |
| wider_face_val | test | face | profile | 12–24 px | 31.5% (1049/3329) [30.0–33.1] | 58.8% (1068/1815) [56.6–61.1] | 43.4% (1444/3329) [41.7–45.1] |
| wider_face_val | test | face | profile | 24–48 px | 73.6% (1952/2651) [71.9–75.3] | 80.4% (1910/2376) [78.7–81.9] | 78.6% (2085/2651) [77.0–80.2] |
| wider_face_val | test | face | profile | 48–96 px | 84.9% (1100/1296) [82.8–86.7] | 89.8% (1192/1328) [88.0–91.3] | 88.3% (1144/1296) [86.4–89.9] |
| wider_face_val | test | face | profile | ≥ 96 px | 93.4% (872/934) [91.6–94.8] | 94.7% (834/881) [93.0–96.0] | 94.1% (879/934) [92.4–95.4] |
| wider_face_val | razem | face | profile | wszystkie rozmiary (drugorzędny) | 43.7% (17107/39112) [43.2–44.2] | 78.1% (17107/21910) [77.5–78.6] | 49.6% (19418/39112) [49.2–50.1] |
| wider_face_val | razem | face | profile | wysokość ≥ 24 px | 78.0% (13002/16676) [77.3–78.6] | 85.4% (13069/15299) [84.9–86.0] | 81.8% (13644/16676) [81.2–82.4] |
| wider_face_val | razem | face | profile | wysokość ≥ 32 px | 82.9% (10354/12486) [82.3–83.6] | 88.5% (10534/11904) [87.9–89.1] | 86.0% (10739/12486) [85.4–86.6] |
| wider_face_val | razem | face | profile | wysokość ≥ 48 px | 87.2% (6648/7624) [86.4–87.9] | 90.9% (6722/7396) [90.2–91.5] | 89.5% (6821/7624) [88.8–90.1] |
| wider_face_val | razem | face | profile | < 12 px | 1.2% (126/10300) [1.0–1.5] | 35.7% (15/42) [23.0–50.8] | 4.9% (507/10300) [4.5–5.4] |
| wider_face_val | razem | face | profile | 12–24 px | 32.8% (3979/12136) [32.0–33.6] | 61.2% (4023/6569) [60.1–62.4] | 43.4% (5267/12136) [42.5–44.3] |
| wider_face_val | razem | face | profile | 24–48 px | 70.2% (6354/9052) [69.2–71.1] | 80.3% (6347/7903) [79.4–81.2] | 75.4% (6823/9052) [74.5–76.3] |
| wider_face_val | razem | face | profile | 48–96 px | 83.8% (3988/4757) [82.8–84.9] | 89.4% (4150/4643) [88.5–90.2] | 86.9% (4135/4757) [85.9–87.9] |
| wider_face_val | razem | face | profile | ≥ 96 px | 92.8% (2660/2867) [91.8–93.7] | 93.4% (2572/2753) [92.4–94.3] | 93.7% (2686/2867) [92.7–94.5] |
| textocr | dev | text | off | wszystkie rozmiary (drugorzędny) | 14.3% (14617/102146) [14.1–14.5] | 41.4% (14617/35278) [40.9–41.9] | 66.7% (68084/102146) [66.4–66.9] |
| textocr | dev | text | off | wysokość ≥ 24 px | 23.2% (8242/35455) [22.8–23.7] | 46.8% (8368/17862) [46.1–47.6] | 71.5% (25357/35455) [71.0–72.0] |
| textocr | dev | text | off | wysokość ≥ 48 px | 30.8% (3611/11741) [29.9–31.6] | 44.9% (3539/7884) [43.8–46.0] | 71.4% (8387/11741) [70.6–72.2] |
| textocr | dev | text | off | < 12 px | 4.6% (1166/25238) [4.4–4.9] | 18.7% (913/4891) [17.6–19.8] | 52.5% (13260/25238) [51.9–53.2] |
| textocr | dev | text | off | 12–24 px | 12.6% (5209/41453) [12.3–12.9] | 42.6% (5336/12525) [41.7–43.5] | 71.1% (29467/41453) [70.6–71.5] |
| textocr | dev | text | off | 24–48 px | 19.5% (4631/23714) [19.0–20.0] | 48.4% (4829/9978) [47.4–49.4] | 71.6% (16970/23714) [71.0–72.1] |
| textocr | dev | text | off | 48–96 px | 28.0% (2490/8885) [27.1–29.0] | 49.8% (2321/4656) [48.4–51.3] | 71.8% (6375/8885) [70.8–72.7] |
| textocr | dev | text | off | ≥ 96 px | 39.3% (1121/2856) [37.5–41.1] | 37.7% (1218/3228) [36.1–39.4] | 70.4% (2012/2856) [68.7–72.1] |
| textocr | test | text | off | wszystkie rozmiary (drugorzędny) | 13.4% (6393/47839) [13.1–13.7] | 40.8% (6393/15687) [40.0–41.5] | 63.1% (30203/47839) [62.7–63.6] |
| textocr | test | text | off | wysokość ≥ 24 px | 24.0% (3608/15003) [23.4–24.7] | 46.8% (3634/7770) [45.7–47.9] | 70.3% (10544/15003) [69.5–71.0] |
| textocr | test | text | off | wysokość ≥ 48 px | 34.1% (1658/4860) [32.8–35.5] | 47.8% (1641/3434) [46.1–49.5] | 67.7% (3290/4860) [66.4–69.0] |
| textocr | test | text | off | < 12 px | 4.8% (589/12272) [4.4–5.2] | 19.8% (460/2318) [18.3–21.5] | 39.3% (4823/12272) [38.4–40.2] |
| textocr | test | text | off | 12–24 px | 10.7% (2196/20564) [10.3–11.1] | 41.1% (2299/5599) [39.8–42.4] | 72.1% (14836/20564) [71.5–72.8] |
| textocr | test | text | off | 24–48 px | 19.2% (1950/10143) [18.5–20.0] | 46.0% (1993/4336) [44.5–47.5] | 71.5% (7254/10143) [70.6–72.4] |
| textocr | test | text | off | 48–96 px | 31.9% (1150/3603) [30.4–33.5] | 50.7% (1160/2289) [48.6–52.7] | 68.4% (2465/3603) [66.9–69.9] |
| textocr | test | text | off | ≥ 96 px | 40.4% (508/1257) [37.7–43.2] | 42.0% (481/1145) [39.2–44.9] | 65.6% (825/1257) [63.0–68.2] |
| textocr | razem | text | off | wszystkie rozmiary (drugorzędny) | 14.0% (21010/149985) [13.8–14.2] | 41.2% (21010/50965) [40.8–41.7] | 65.5% (98287/149985) [65.3–65.8] |
| textocr | razem | text | off | wysokość ≥ 24 px | 23.5% (11850/50458) [23.1–23.9] | 46.8% (12002/25632) [46.2–47.4] | 71.2% (35901/50458) [70.8–71.5] |
| textocr | razem | text | off | wysokość ≥ 48 px | 31.7% (5269/16601) [31.0–32.5] | 45.8% (5180/11318) [44.9–46.7] | 70.3% (11677/16601) [69.6–71.0] |
| textocr | razem | text | off | < 12 px | 4.7% (1755/37510) [4.5–4.9] | 19.0% (1373/7209) [18.2–20.0] | 48.2% (18083/37510) [47.7–48.7] |
| textocr | razem | text | off | 12–24 px | 11.9% (7405/62017) [11.7–12.2] | 42.1% (7635/18124) [41.4–42.8] | 71.4% (44303/62017) [71.1–71.8] |
| textocr | razem | text | off | 24–48 px | 19.4% (6581/33857) [19.0–19.9] | 47.7% (6822/14314) [46.8–48.5] | 71.5% (24224/33857) [71.1–72.0] |
| textocr | razem | text | off | 48–96 px | 29.1% (3640/12488) [28.4–30.0] | 50.1% (3481/6945) [48.9–51.3] | 70.8% (8840/12488) [70.0–71.6] |
| textocr | razem | text | off | ≥ 96 px | 39.6% (1629/4113) [38.1–41.1] | 38.9% (1699/4373) [37.4–40.3] | 69.0% (2837/4113) [67.5–70.4] |
| textocr | dev | text | profile | wszystkie rozmiary (drugorzędny) | 14.3% (14617/102146) [14.1–14.5] | 41.4% (14617/35278) [40.9–41.9] | 66.7% (68084/102146) [66.4–66.9] |
| textocr | dev | text | profile | wysokość ≥ 24 px | 23.2% (8242/35455) [22.8–23.7] | 46.8% (8368/17862) [46.1–47.6] | 71.5% (25357/35455) [71.0–72.0] |
| textocr | dev | text | profile | wysokość ≥ 48 px | 30.8% (3611/11741) [29.9–31.6] | 44.9% (3539/7884) [43.8–46.0] | 71.4% (8387/11741) [70.6–72.2] |
| textocr | dev | text | profile | < 12 px | 4.6% (1166/25238) [4.4–4.9] | 18.7% (913/4891) [17.6–19.8] | 52.5% (13260/25238) [51.9–53.2] |
| textocr | dev | text | profile | 12–24 px | 12.6% (5209/41453) [12.3–12.9] | 42.6% (5336/12525) [41.7–43.5] | 71.1% (29467/41453) [70.6–71.5] |
| textocr | dev | text | profile | 24–48 px | 19.5% (4631/23714) [19.0–20.0] | 48.4% (4829/9978) [47.4–49.4] | 71.6% (16970/23714) [71.0–72.1] |
| textocr | dev | text | profile | 48–96 px | 28.0% (2490/8885) [27.1–29.0] | 49.8% (2321/4656) [48.4–51.3] | 71.8% (6375/8885) [70.8–72.7] |
| textocr | dev | text | profile | ≥ 96 px | 39.3% (1121/2856) [37.5–41.1] | 37.7% (1218/3228) [36.1–39.4] | 70.4% (2012/2856) [68.7–72.1] |
| textocr | test | text | profile | wszystkie rozmiary (drugorzędny) | 13.4% (6393/47839) [13.1–13.7] | 40.8% (6393/15687) [40.0–41.5] | 63.1% (30203/47839) [62.7–63.6] |
| textocr | test | text | profile | wysokość ≥ 24 px | 24.0% (3608/15003) [23.4–24.7] | 46.8% (3634/7770) [45.7–47.9] | 70.3% (10544/15003) [69.5–71.0] |
| textocr | test | text | profile | wysokość ≥ 48 px | 34.1% (1658/4860) [32.8–35.5] | 47.8% (1641/3434) [46.1–49.5] | 67.7% (3290/4860) [66.4–69.0] |
| textocr | test | text | profile | < 12 px | 4.8% (589/12272) [4.4–5.2] | 19.8% (460/2318) [18.3–21.5] | 39.3% (4823/12272) [38.4–40.2] |
| textocr | test | text | profile | 12–24 px | 10.7% (2196/20564) [10.3–11.1] | 41.1% (2299/5599) [39.8–42.4] | 72.1% (14836/20564) [71.5–72.8] |
| textocr | test | text | profile | 24–48 px | 19.2% (1950/10143) [18.5–20.0] | 46.0% (1993/4336) [44.5–47.5] | 71.5% (7254/10143) [70.6–72.4] |
| textocr | test | text | profile | 48–96 px | 31.9% (1150/3603) [30.4–33.5] | 50.7% (1160/2289) [48.6–52.7] | 68.4% (2465/3603) [66.9–69.9] |
| textocr | test | text | profile | ≥ 96 px | 40.4% (508/1257) [37.7–43.2] | 42.0% (481/1145) [39.2–44.9] | 65.6% (825/1257) [63.0–68.2] |
| textocr | razem | text | profile | wszystkie rozmiary (drugorzędny) | 14.0% (21010/149985) [13.8–14.2] | 41.2% (21010/50965) [40.8–41.7] | 65.5% (98287/149985) [65.3–65.8] |
| textocr | razem | text | profile | wysokość ≥ 24 px | 23.5% (11850/50458) [23.1–23.9] | 46.8% (12002/25632) [46.2–47.4] | 71.2% (35901/50458) [70.8–71.5] |
| textocr | razem | text | profile | wysokość ≥ 48 px | 31.7% (5269/16601) [31.0–32.5] | 45.8% (5180/11318) [44.9–46.7] | 70.3% (11677/16601) [69.6–71.0] |
| textocr | razem | text | profile | < 12 px | 4.7% (1755/37510) [4.5–4.9] | 19.0% (1373/7209) [18.2–20.0] | 48.2% (18083/37510) [47.7–48.7] |
| textocr | razem | text | profile | 12–24 px | 11.9% (7405/62017) [11.7–12.2] | 42.1% (7635/18124) [41.4–42.8] | 71.4% (44303/62017) [71.1–71.8] |
| textocr | razem | text | profile | 24–48 px | 19.4% (6581/33857) [19.0–19.9] | 47.7% (6822/14314) [46.8–48.5] | 71.5% (24224/33857) [71.1–72.0] |
| textocr | razem | text | profile | 48–96 px | 29.1% (3640/12488) [28.4–30.0] | 50.1% (3481/6945) [48.9–51.3] | 70.8% (8840/12488) [70.0–71.6] |
| textocr | razem | text | profile | ≥ 96 px | 39.6% (1629/4113) [38.1–41.1] | 38.9% (1699/4373) [37.4–40.3] | 69.0% (2837/4113) [67.5–70.4] |

## 7. NVDEC i NVENC (fps całego fragmentu)

| rozdzielczość | NVDEC fps | dekodowanie CPU fps | przyspieszenie | NVENC fps | libx264 fps | przyspieszenie |
|---|---|---|---|---|---|---|
| 720p | 653.3 | 883.8 | x0.74 | 469.9 | 250.6 | x1.88 |
| 1080p | 463.4 | 549.4 | x0.84 | 283.7 | 126.3 | x2.25 |
| 2160p (skalowanie syntetyczne) | 177.2 | 191.0 | x0.93 | 86.8 | 32.7 | x2.65 |

## 8. Anomalie

- Profil faktyczny w E0/doctor to „nieznany”, a zadano gpu (wynik nie jest pomiarem GPU).
- E1 720p twarze (YuNet): GPU 0.94x < 2x CPU.
- E1 1080p twarze (YuNet): GPU 1.49x < 2x CPU.
- E1 1080p tekst (PP-OCRv3): GPU 1.22x < 2x CPU.
- E1 4k twarze (YuNet): GPU 1.01x < 2x CPU.
- 2160p: skalowanie syntetyczne (powiększenie)

## Dodatkowo: pliki `docs/pomiary/*.json`

| plik | data | wierszy |
|---|---|---|
| `2026-12-14_laptop-cpu_odzyskiwanie_demo.json` | 2026-12-14 | n/d |
| `2026-12-14_laptop-cpu_pipeline_demo.json` | 2026-12-14 | n/d |
| `2026-12-14_laptop-cpu_pp4av_wider_duplikaty.json` | 2026-12-14 | n/d |
| `2026-12-14_laptop-cpu_tablice_czas.json` | 2026-12-14 | n/d |
| `2026-12-14_laptop-cpu_tekst_syntetyczny.json` | 2026-12-14 | n/d |
| `2026-12-16_laptop-cpu_pp4av_progi.json` | 2026-12-16 | n/d |
| `2026-12-16_rtx3060ti_pp4av_progi.json` | 2026-12-16 | n/d |
| `2026-12-17_laptop-cpu_pp4av_baseline_diagnoza_iou_24px.json` | 2026-12-17 | n/d |
| `2026-12-17_laptop-cpu_pp4av_format_per_podfolder.json` | 2026-12-17 | n/d |
| `2026-12-17_laptop-cpu_pp4av_gt_koszyki_rozmiaru.json` | 2026-12-17 | n/d |
| `2026-12-17_laptop-cpu_pp4av_kafelki640_diagnoza_iou_24px.json` | 2026-12-17 | n/d |
| `2026-12-17_laptop-cpu_pp4av_selftest_ewaluatora.json` | 2026-12-17 | n/d |
| `2026-12-17_laptop-cpu_pp4av_skala_baseline_prog0.5_iou0.3.json` | 2026-12-17 | n/d |
| `2026-12-17_laptop-cpu_pp4av_skala_baseline_prog0.5_iou0.5.json` | 2026-12-17 | n/d |
| `2026-12-17_laptop-cpu_pp4av_skala_kafelki640_prog0.5_iou0.3.json` | 2026-12-17 | n/d |
| `2026-12-17_laptop-cpu_pp4av_skala_kafelki640_prog0.5_iou0.5.json` | 2026-12-17 | n/d |
| `2026-12-17_laptop-cpu_wider_face_val_kontrola_pomiaru.json` | 2026-12-17 | n/d |
| `2026-12-17_rtx3060ti_bench_cpu_detekcja.json` | 2026-12-17 | 14 |
| `2026-12-17_rtx3060ti_bench_gpu.json` | 2026-12-17 | 22 |
| `2026-12-18_laptop-cpu_pp4av_protokol_pelny_profil_dev.json` | 2026-12-18 | n/d |
| `2026-12-18_laptop-cpu_pp4av_protokol_skala_baseline.json` | 2026-12-18 | n/d |
| `2026-12-18_laptop-cpu_pp4av_protokol_skala_kafelki640.json` | 2026-12-18 | n/d |
| `2026-12-18_laptop-cpu_wider_face_val_protokol_limit200.json` | 2026-12-18 | n/d |
| `2026-12-19_laptop-cpu_detektor_twarzy_eksperyment.json` | 2026-12-19 | n/d |
| `2026-12-19_laptop-cpu_klip_demo.json` | 2026-12-19 | n/d |
| `2026-12-19_laptop-cpu_video1.json` | 2026-12-19 | n/d |
| `2026-12-19_laptop-cpu_video2.json` | 2026-12-19 | n/d |
