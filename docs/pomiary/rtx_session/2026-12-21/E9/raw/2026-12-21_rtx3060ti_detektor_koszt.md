# Koszt detektorów twarzy (rtx3060ti, profil gpu, cuda)

| model | wariant | rozdzielczość | kafelki | mediana ms | średnia ms | VRAM szczyt MiB |
|---|---|---|---|---|---|---|
| yunet | a | 720p | 0 | 8.14 | 8.45 | 175 |
| yunet | a | 1080p | 0 | 8.31 | 8.74 | 175 |
| yunet | a | 4K | 0 | 7.26 | 7.32 | 175 |
| yunet | c | 720p | 6 | 57.62 | 59.15 | 54 |
| yunet | c | 1080p | 8 | 72.74 | 75.3 | 54 |
| yunet | c | 4K | 40 | 360.83 | 361.55 | 54 |
| scrfd10g | a | 720p | 0 | 13.87 | 13.21 | 142 |
| scrfd10g | a | 1080p | 0 | 9.78 | 10.05 | 142 |
| scrfd10g | a | 4K | 0 | 9.99 | 10.03 | 142 |
| scrfd10g | b | 720p | 0 | 20.23 | 20.39 | 2947 |
| scrfd10g | b | 1080p | 0 | 44.79 | 44.41 | 2947 |
| scrfd10g | b | 4K | 0 | 154.05 | 153.69 | 2947 |
| scrfd10g | c | 720p | 6 | 77.88 | 78.3 | 142 |
| scrfd10g | c | 1080p | 8 | 99.1 | 100.67 | 142 |
| scrfd10g | c | 4K | 40 | 416.64 | 419.28 | 142 |
