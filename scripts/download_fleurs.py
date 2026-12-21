"""Pobiera części testowe FLEURS (pl_pl, en_us) do data/samples/public/fleurs.
Bez --yes tylko wypisuje listę plików i ich rozmiar."""
import sys
from pathlib import Path

from huggingface_hub import HfApi, hf_hub_download

LANGS = ("pl_pl", "en_us")
DEST = Path("data/samples/public/fleurs")

info = HfApi().dataset_info("google/fleurs", files_metadata=True)
selected = [s for s in info.siblings if any(lang in s.rfilename for lang in LANGS) and "test" in s.rfilename]
if not selected:
    print("Nie znaleziono plików testowych. Pierwsze pliki w repozytorium:")
    for s in info.siblings[:40]:
        print(" ", s.rfilename)
    sys.exit(1)
total = sum(s.size or 0 for s in selected)
print(f"{len(selected)} plików, {total / 1e6:.0f} MB")
for s in selected:
    print(" ", s.rfilename, s.size)
if "--yes" not in sys.argv:
    print("Dodaj --yes, aby pobrać.")
    sys.exit(0)
DEST.mkdir(parents=True, exist_ok=True)
for s in selected:
    hf_hub_download("google/fleurs", s.rfilename, repo_type="dataset", local_dir=DEST)
print("Gotowe:", DEST)