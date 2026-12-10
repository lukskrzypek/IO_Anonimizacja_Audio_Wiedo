#!/usr/bin/env python3
"""Jednorazowe pobranie modeli faster-whisper (jedyny krok wymagający sieci).

    python scripts/download_models.py tiny base small --dir models
Potem ustaw ANON_AUDIO_MODEL_DIR=models; moduł audio działa już w pełni offline.
"""

import argparse

from faster_whisper import download_model

ap = argparse.ArgumentParser()
ap.add_argument("models", nargs="+", help="np. tiny base small medium")
ap.add_argument("--dir", default="models")
a = ap.parse_args()
for m in a.models:
    print(m, "->", download_model(m, cache_dir=a.dir))
