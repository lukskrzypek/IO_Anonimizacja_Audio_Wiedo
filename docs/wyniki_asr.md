# Wyniki ASR: WER i porównanie modeli

**Uwaga: próbki TTS nie są reprezentatywne dla FR-07 (WER ≤ 10%).** Nie ma w nich szumu,
akcentów ani nakładających się głosów, a każda ma tylko kilka zdań. Wynik na nich służy do
porównania modeli i wykrywania regresji. Końcowy pomiar wymaga prawdziwych nagrań, które
zespół dopiero przygotowuje.

Wcześniejszy pomiar dla polskiego TTS (37,7% WER) nie zamieniał cyfr na słowa, więc nie jest
porównywalny z WER znormalizowanym poniżej.

## Co jest liczone

- **WER surowy:** słowa rozdzielone spacjami, bez żadnych zmian.
- **WER znormalizowany:** NFC, małe litery, bez interpunkcji, cyfry zamienione na słowa
  (`--normalize-numbers`). Zasady czytania liczb opisuje `src/audio/text_normalize.py`.
- **RTF:** czas transkrypcji / długość nagrania, bez czasu ładowania modelu.

Znane zawyżenia WER: e-mail zapisany jako `a.b@c.com` wobec "a kropka b małpa c kropka com",
liczebniki porządkowe i odmienione, lata czytane parami po angielsku.

## Komendy (PowerShell 5.1, z korzenia repo)

```powershell
python scripts/download_models.py base
python scripts/download_models.py small
python scripts/make_speech_samples.py
python scripts/eval_wer.py --wav data/samples/speech_pl.wav --model base --model-dir models --normalize-numbers --out data/output/wer_pl_base.json
python scripts/eval_wer.py --wav data/samples/speech_pl.wav --model small --model-dir models --normalize-numbers --out data/output/wer_pl_small.json
python scripts/eval_wer.py --wav data/samples/speech_en.wav --model base --model-dir models --normalize-numbers --out data/output/wer_en_base.json
python scripts/eval_wer.py --wav data/samples/speech_en.wav --model small --model-dir models --normalize-numbers --out data/output/wer_en_small.json
```

Profil domyślny to CPU i int8. Przed pomiarem RTF zamknij inne obciążające programy.

## Wyniki (pomiar z 2026-12-17, CPU, int8)

| Próbka | Model | WER surowy | WER znormalizowany | S / D / I (znorm.) | RTF |
|---|---|---|---|---|---|
| speech_pl | base | 50,00% | 28,30% | 12 / 2 / 1 | 0,061 |
| speech_pl | small | 36,54% | 22,64% | 7 / 5 / 0 | 0,164 |
| speech_en | base | 26,98% | 4,55% | 1 / 2 / 0 | 0,049 |
| speech_en | small | 23,81% | 4,55% | 1 / 2 / 0 | 0,147 |

Procesor: AMD Ryzen 5 3600 6-Core · Commit: c5a024b

Wnioski (tylko dla TTS): po polsku `small` ma WER o ok. 6 punktów niższy niż `base` i działa ok.
2,7 razy wolniej; po angielsku oba dają ten sam WER. Polski wynik jest powyżej progu 10%.
Próbki mają ok. 50-70 słów, więc jeden błąd to ok. 1,5-2 punkty.

## Długie nagrania (FR-01: do 30 minut)

### Pamięć kodu modułu audio

Dekodowanie do 16 kHz mono idzie blokami; w pamięci jest tylko wynik (ok. 115 MB dla 30 min)
i bieżący blok. Pomiar `tracemalloc` samej funkcji `decode_16k_mono` dla 30 min (Linux, WAV,
bez modelu):

| Wejście | Przed zmianą | Po zmianie |
|---|---|---|
| mono 16 kHz int16 | 231 MB | 116 MB |
| stereo 48 kHz int16 | 3571 MB | 118 MB |

Próbki wynikowe są bit w bit takie same jak przed zmianą. Wyciszanie i zapis były już
strumieniowe. Liczby nie obejmują pamięci faster-whisper (model i cechy całego nagrania),
którą trzeba zmierzyć na komputerze docelowym.

### Komendy (PowerShell 5.1)

```powershell
python scripts/make_speech_samples.py
python scripts/bench_audio_long.py --lang pl --model-dir models --minutes 1
python scripts/bench_audio_long.py --lang pl --model-dir models
```

Skrypt wypisuje długość nagrania, czas całkowity, czas ASR, czas wyciszania i RTF. Nagranie to
powtarzana krótka próbka TTS, więc liczba detekcji i RTF są tylko orientacyjne.

### Pomiar pamięci (ręcznie, Menedżer zadań)

1. Otwórz Menedżer zadań (Ctrl+Shift+Esc), karta **Szczegóły**.
2. Kliknij prawym przyciskiem nagłówek kolumn, **Wybierz kolumny**, zaznacz
   **Szczytowy zestaw roboczy (pamięć)**.
3. Uruchom pomiar 30-minutowy i znajdź proces `python.exe` (ten, który zużywa najwięcej).
4. Tuż przed końcem odczytaj kolumnę szczytowego zestawu roboczego (znika razem z procesem).

| Próbka | Model | Długość | Czas całkowity | RTF | Szczyt pamięci |
|---|---|---|---|---|---|
| speech_pl | base | 30 min | 113,45 s (ASR 113,22 s) | 0,063 | brak pomiaru |

Data pomiaru: 2026-12-17 · RAM komputera: 16 GB · Procesor: AMD Ryzen 5 3600 6-Core