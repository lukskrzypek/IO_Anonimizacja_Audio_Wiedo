"""Wyciąga obrazy walidacyjne TextOCR z train_val_images.zip do val_images/."""
import json
import sys
import zipfile
from pathlib import Path

d = Path("data/samples/public/textocr")
data = json.loads((d / "TextOCR_0.1_val.json").read_text(encoding="utf-8"))
imgs = data["imgs"]


def basename(key, entry):
    for field in ("file_name", "filename", "path"):
        if entry.get(field):
            return Path(entry[field]).name
    return f"{entry.get('id', key)}.jpg"


wanted = {basename(k, v) for k, v in imgs.items() if v.get("set", "val") == "val"}
print(f"Obrazy walidacyjne w JSON: {len(wanted)}")

out = d / "val_images"
out.mkdir(exist_ok=True)
found = set()
with zipfile.ZipFile(d / "train_val_images.zip") as z:
    names = z.namelist()
    for member in names:
        name = Path(member).name
        if name in wanted and name not in found:
            (out / name).write_bytes(z.read(member))
            found.add(name)
print(f"Wyciągnięto: {len(found)} z {len(wanted)}")
missing = sorted(wanted - found)
if missing:
    print("Brakuje (przykłady):", missing[:5])
    print("Przykładowe nazwy w archiwum:", [Path(n).name for n in names[:5]])
    sys.exit(1)