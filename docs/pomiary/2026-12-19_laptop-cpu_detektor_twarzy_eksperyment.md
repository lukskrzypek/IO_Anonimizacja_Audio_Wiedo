# Eksperyment detektora twarzy (laptop-cpu, profil gpu na CPU)

Protokół: IoU ≥ 0,5. Próg ufności wybrany na części `dev` próbki WIDER 500 (maks. F1, twarze ≥ 32 px).
Wynik główny: WIDER val, 500 obrazów, ziarno 42, recall ≥ 32 px (n = 1822). Uzupełnienie: PP4AV dev, recall ≥ 24 px (n = 515).
Koszt ms/obraz i VRAM: niezmierzony (pomiar tylko na RTX).

| model | wariant | próg | recall ≥ 32 px (WIDER) | recall ≥ 24 px (PP4AV dev) | precision (WIDER ≥ 32 px) | ms/obraz | decyzja |
|---|---|---|---|---|---|---|---|
| YuNet 2023mar | a | 0,6 | 79,4% (1447/1822) | 16,1% | 92,4% | niezmierzono | odniesienie |
| SCRFD-10G | a | 0,4 | 91,5% (1668/1822) | 40,0% | 95,4% | niezmierzono | +12,1 pkt vs YuNet a; koszt RTX niezmierzony; nie wdrażać |
| SCRFD-10G | b | 0,4 | 90,5% (1648/1822) | 62,5% | 95,1% | niezmierzono | brak odpowiednika YuNet; koszt RTX niezmierzony; nie wdrażać |
| YuNet 2023mar | c | 0,6 | 78,3% (1427/1822) | 22,7% | 92,0% | niezmierzono | odniesienie przy kafelkach |
| SCRFD-10G | c | 0,5 | 88,9% (1619/1822) | 54,8% | 96,7% | niezmierzono | +10,5 pkt vs YuNet c; koszt RTX niezmierzony; nie wdrażać |

PP4AV test (raz, SCRFD-10G wariant a, próg 0,4): recall ≥ 24 px 34,7% (133/383), precision 49,0% (75/153). Wszystkie rozmiary (drugorzędny): recall 17,9% (449/2507).

Cel 97% nieosiągnięty. `src/vision/detectors.py` bez zmian.
