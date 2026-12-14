# Pomiary

Wyniki pomiarów zapisujemy tutaj jako `<RRRR-MM-DD>_<maszyna>_<nazwa>.json` (pola: data, maszyna
`laptop-cpu` lub `rtx3060ti`, profil, commit, próbka, metryka, wynik, liczebność próby, uwagi),
a nie do `STATUS.md` (konflikty przy merge). Tu dopisujemy po jednym wierszu na plik.

| Plik | Maszyna / profil | Próbka | Metryka | Skrót wyniku | Uwagi |
|---|---|---|---|---|---|
| `2026-12-14_laptop-cpu_tekst_syntetyczny.json` | laptop-cpu / dev | 7 napisów PL/EN 12–110 px (720p) na jednolitym tle, ffmpeg drawtext | czas detekcji tekstu na klatkę, pokrycie napisów >= 0,9 | 720p ok. 181 ms, 1080p ok. 341 ms, 4K z kafelkami ok. 2,3 s (mediana, 5 powtórzeń); 7/7 napisów pokryte w każdej rozdzielczości | syntetyk, nie dowód FR-05 (95%); RTX niezmierzony (`scripts/measure_text.py --machine rtx3060ti --profile gpu`) |
| `2026-12-14_laptop-cpu_pipeline_demo.json` | laptop-cpu / dev | klip demo 27,8 s, 720p, TTS pl + 2 napisy, zakres face,txt,audio | czas etapów pipeline (przebieg zimny) | razem 118 s (4,25x czasu rzeczywistego): video 112,4 s, audio 4,5 s, mux 0,6 s, split 0,5 s, validate 0,1 s | 1 przebieg; `plates_inactive` (brak wag tablic); profil gpu do zmierzenia na RTX (`scripts/measure_pipeline.py --machine rtx3060ti --profile gpu`) |
| `2026-12-14_laptop-cpu_odzyskiwanie_demo.json` | laptop-cpu / dev | klip demo 27,8 s, 720p, zakres face,txt,audio | zapis oryginałów i odzyskanie: czas, rozmiar blobów, PSNR masek | zapis 22,5 s, odzyskanie 21,7 s; 102 kawałki obrazu 8,04 MB + audio 0,56 MB; PSNR masek 33,5–38,3 dB (mediana 37,1) | 1 przebieg; `plates_inactive`; gpu do zmierzenia na RTX (`scripts/measure_restore.py --machine rtx3060ti --profile gpu`) |
| `2026-12-14_laptop-cpu_tablice_czas.json` | laptop-cpu / dev | klatka `video1.mp4` skalowana do 720p/1080p/4K (obecność tablic nie sprawdzana) | czas detekcji tablic na klatkę (YOLOv9-t 640, próg 0,15, kafelki od 2400 px) | 720p ok. 127 ms, 1080p ok. 138 ms, 4K z kafelkami ok. 1,14 s (mediana, 5 powtórzeń) | tylko czas, bez skuteczności; 4K dało 15 wykryć na klatce bez znanych tablic (próg 0,15 + kafelki: do sprawdzenia na PP4AV); `gpu` i PP4AV na RTX (`scripts/measure_plates.py --machine rtx3060ti --profile gpu`) |
| `2026-12-14_laptop-cpu_pp4av_wider_duplikaty.json` | laptop-cpu / dev | PP4AV bez fisheye (3 203 obrazy) i WIDER FACE val (3 226) | pary o odległości Hamminga dHash 8x8 ≤ 5 | PP4AV dev–test: 0 par; PP4AV–WIDER: 9 par (fałszywe, sprawdzona 1 para); 127 s | tylko prawie identyczne kadry; brak par nie dowodzi niezależności tras |
