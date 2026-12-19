# Benchmark GPU, RTX 3060 Ti (8 GB), 2026-12-17

Dane: `2026-12-17_rtx3060ti_bench_gpu.json` (profil `gpu`) i `2026-12-17_rtx3060ti_bench_cpu_detekcja.json`
(profil `dev`, ten sam skrypt, CPU jako punkt odniesienia). Skrypt: `scripts/bench_gpu.py`, commit w historii gałęzi.
Próbki: syntetyczne `testsrc2` H.264 (1080p, 4K), 3 s, 30 kl./s, generowane przez sam skrypt
(`make_samples.py` nie robi 4K). Detekcja: 20 klatek, model tablic `yolo-v9-s-608-license-plates-end2end.onnx`
(w tabelach skryptu błędnie opisany jako „YOLOX-s"). Próbki bez twarzy, więc FPS = koszt modelu, nie skuteczność.
Pojedynczy przebieg; na karcie stale ~0,9–1,2 GB zajmuje pulpit (Discord, przeglądarki).

## Sprawdzenie środowiska

| Kontrola | Wynik |
|---|---|
| `nvidia-smi` | RTX 3060 Ti, 8192 MiB, sterownik 610.88, CUDA UMD 13.3 |
| onnxruntime-gpu 1.32.0, dostawcy | `TensorrtExecutionProvider`, `CUDAExecutionProvider`, `CPUExecutionProvider` |
| `ctranslate2.get_cuda_device_count()` | 1 |
| ffmpeg: enkodery | `h264_nvenc`, `hevc_nvenc`, `av1_nvenc`; hwaccel `cuda` jest |
| NVENC, próbne kodowanie 1 klatki 1080p | przeszło (kod 0, plik 112 KB) |

**Pułapka:** sama obecność `CUDAExecutionProvider` na liście nie znaczy, że działa. W `.venv` DLL CUDA leżą w
`site-packages\nvidia\...\bin` i nie ma ich na `PATH`. Bez tego ONNX Runtime wypisuje
`cublasLt64_13.dll is missing`, po cichu spada na CPU (pierwszy przebieg pokazywał „cuda", a liczby były CPU),
a faster-whisper kończy się `Library cublas64_12.dll is not found`. W skrypcie dodano rejestrację tych katalogów
oraz prawdziwy test, że sesja startuje na CUDA. Kod pipeline (`src/`) nie rejestruje tych katalogów
(zob. wnioski).

## Dekodowanie i kodowanie (kl./s, FFmpeg)

| Próbka | Dek. CPU | Dek. NVDEC (`-hwaccel cuda`) | Transk. CPU (libx264 veryfast) | Transk. GPU (NVDEC+NVENC p4) |
|---|---|---|---|---|
| 1080p | 282 | 173 | 135 | 116 |
| 4K | 183 | 91 | 47 | 61 |

Na syntetycznym, łatwym obrazie CPU wygrywa w 1080p, a NVENC daje ok. +30% tylko w 4K (przy większym obciążeniu
prawdziwym materiałem różnica na korzyść GPU urośnie, bo libx264 zwolni; tu zaniżone). Zaletą GPU jest odciążenie
procesora na czas detekcji.

## Detekcja (kl./s, ms/klatka), te same próbki

| Próbka | Detektor | CPU (`dev`) | GPU (`gpu`) |
|---|---|---|---|
| 1080p | twarze YuNet | 11,5 (86,7 ms) | 18,3 (54,6 ms) |
| 1080p | tablice YOLOv9-s | 8,0 (125,5 ms) | 46,6 (21,4 ms) |
| 4K | twarze YuNet (kafelki) | 5,3 (187,7 ms) | 7,7 (129,4 ms) |
| 4K | tablice YOLOv9-s (kafelki) | 0,5 (1974 ms) | 2,6 (383 ms) |

Wnioski: tablice zyskują 6x (1080p) i 5x (4K). YuNet zyskuje niewiele (małe wejście 640x640, narzut przed- i
po-przetwarzania na CPU dominuje). Razem twarze+tablice daje na GPU ok. 13 kl./s w 1080p i ok. 1,9 kl./s w 4K,
więc 4K w czasie rzeczywistym wymaga rzadszej detekcji (co N-ta klatka + tracking) albo niższej rozdzielczości detekcji.

## VRAM (przyrost ponad stan początkowy, NVML, próbka 4K)

| Scenariusz | Przyrost | Szczyt na karcie (z pulpitem ~1,2 GB) | Mieści się w 8 GB |
|---|---|---|---|
| detektory (YuNet + tablice) osobno | 321 MB | 1516 MB | tak |
| Whisper `small` (float16) osobno | 1003 MB | 2198 MB | tak |
| sekwencyjnie, jeden proces | 1035 MB | 2234 MB | tak |
| naraz, dwa procesy | 1288 MB | 2483 MB | tak |

Wiersze „VRAM twarze/tablice (szczyt ponad start) 0,0 MB" w tabelach JSON są artefaktem: model ładuje się w
rozgrzewce przed uruchomieniem monitora. Wiarygodne są wiersze scenariuszy powyżej.
Whisper mierzony na 30 s szumu, `beam_size=1`; przy `beam_size=5` i prawdziwej mowie szczyt będzie nieco wyższy.

## Wniosek i propozycja

YuNet + Whisper `small` mieszczą się razem w 8 GB z dużym zapasem (naraz ok. 1,3 GB przyrostu, ok. 2,5 GB
łącznie z pulpitem), więc zmiana architektury nie jest wymagana. Zalecenia zabezpieczające:

1. Modele nadal sekwencyjnie albo w osobnych procesach (przyrost 1,0 vs 1,3 GB: różnica niewielka, ale
   odizolowane procesy zwalniają VRAM przy zakończeniu).
2. Zapas dla większych modeli (Whisper `medium` ok. 2–3 GB, kafelki 4K): zostawić ≥ 1 GB; pulpit zajmuje do 1,2 GB.
3. 4K: detekcja na przeskalowanym obrazie (~1080p) i/lub co N-ta klatka z trackingiem; kafelki 4K tablic
   kosztują 383 ms/klatkę.
4. Pipeline i testy pod Windows: dodać rejestrację katalogów `nvidia\*\bin` (jak w `bench_gpu.py`) albo
   ustawić `PATH` w skrypcie startowym. Bez tego profil `gpu` działa po cichu na CPU. Nie zmieniano `src/`.
