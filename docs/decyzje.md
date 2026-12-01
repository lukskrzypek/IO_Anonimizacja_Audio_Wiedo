# Decyzje techniczne

## 2026-12-01 · FFmpeg jako proces i rejestr modułów

- FFmpeg i ffprobe są wołane przez `subprocess`, bez wiązania biblioteki z procesem Pythona.
  Licencja FFmpeg (LGPL albo GPL) zależy od konkretnego builda i nie wchodzi do zależności pip.
- Moduły `vision` i `audio` podpinane są przez rejestr w `src/core/registry.py`
  (sygnatury z CONTRACTS.md, sekcje 3 i 4). `pipeline` nie importuje tych pakietów,
  więc podmiana atrapy nie wymaga zmian w rdzeniu.
- Atrapa wideo nie przekodowuje obrazu (`-c:v copy`). Kodowanie obrazu (NVENC albo libx264,
  zależnie od profilu) dojdzie razem z prawdziwym modułem wideo.

## 2026-12-01 · Extra `gpu`: ONNX Runtime

- Zależność opcjonalna `onnxruntime-gpu` (extra `[gpu]` w `pyproject.toml`) jest środowiskiem
  pod detektory z tygodnia 2. Samych modeli jeszcze nie wybrano i skrypt ich nie pobiera.
- Licencja pakietu: MIT. Wariant CPU zostaje poza obowiązkowymi zależnościami, żeby laptop
  bez CUDA nie ściągał stosu GPU przy `pip install -e ".[dev]"`.
