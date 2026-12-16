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

## Tabela (uzupełnia człowiek po uruchomieniu)

| Próbka | Model | WER surowy | WER znormalizowany | S / D / I (znorm.) | RTF |
|---|---|---|---|---|---|
| speech_pl | base | ____ | ____ | ____ | ____ |
| speech_pl | small | ____ | ____ | ____ | ____ |
| speech_en | base | ____ | ____ | ____ | ____ |
| speech_en | small | ____ | ____ | ____ | ____ |

Data pomiaru: ____ · Procesor: ____ · Commit: ____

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
| speech_pl | base | 30 min | ____ | ____ | ____ |

Data pomiaru: ____ · RAM komputera: ____ · Procesor: ____
