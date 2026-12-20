#!/usr/bin/env python3
"""Dotrenowanie YOLOX-s na tablicach i eksport do ONNX (środowisko z GPU: RTX albo Colab).

NIE URUCHAMIAĆ na laptopie dev. Skrypt napisany w A2.2, jeszcze niewykonany ani nieprzetestowany
(brak torch/yolox w `.venv`, brak zbioru). Nie pobiera niczego: wagi startowe COCO podajesz sam
(``--pretrained``) po decyzji licencyjnej (docs/decyzje.md: status wag COCO niepotwierdzony).

    pip install yolox   # w środowisku GPU, razem z torch dla CUDA
    python scripts/prepare_plates_dataset.py --out datasets/plates --i-confirm-licenses
    python scripts/train_plates.py --data datasets/plates --pretrained yolox_s.pth --epochs 60
    python scripts/train_plates.py --data datasets/plates --export-only runs/plates/best_ckpt.pth

Szacunek (niezmierzony): 8 tys. obrazów, 640 px, 60 epok, RTX 3060 Ti, batch 16, fp16: 3–6 h.
Wynik: ``models/plates_yolox_s.onnx`` (zgodny z ``plate_output_decoded: false`` w profiles.yaml).
Zbiór treningowy jest rozłączny ze zbiorem testowym; skrypt odmawia pracy na ``data/samples``.
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
from pathlib import Path

_EXP_TEMPLATE = '''"""YOLOX-s, tablice (1 klasa). Wygenerowany przez scripts/train_plates.py."""
import os

from yolox.exp import Exp as BaseExp


class Exp(BaseExp):
    def __init__(self):
        super().__init__()
        self.depth = 0.33
        self.width = 0.50
        self.num_classes = 1
        self.data_dir = r"{data}"
        self.train_ann = "instances_train2017.json"
        self.val_ann = "instances_val2017.json"
        self.input_size = (640, 640)
        self.test_size = (640, 640)
        self.max_epoch = {epochs}
        self.warmup_epochs = 3
        self.no_aug_epochs = 5
        self.eval_interval = 5
        self.exp_name = "plates"
        self.output_dir = r"{runs}"
'''


def check_data_dir(data: Path) -> None:
    resolved = data.resolve().as_posix().lower()
    if "data/samples" in resolved:
        raise SystemExit("Zbiór treningowy nie może być w data/samples (zbiór testowy).")
    for needed in ("annotations/instances_train2017.json", "annotations/instances_val2017.json"):
        if not (data / needed).is_file():
            raise SystemExit(f"Brak pliku {needed} w {data} (uruchom prepare_plates_dataset.py).")


def write_exp(path: Path, data: Path, runs: Path, epochs: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        _EXP_TEMPLATE.format(data=data.resolve(), runs=runs.resolve(), epochs=epochs),
        encoding="utf-8",
    )


def train_command(exp: Path, pretrained: Path, batch: int, devices: int) -> list[str]:
    return [
        sys.executable, "-m", "yolox.tools.train",
        "-f", str(exp), "-d", str(devices), "-b", str(batch),
        "--fp16", "-o", "-c", str(pretrained),
    ]  # fmt: skip


def export_command(exp: Path, checkpoint: Path, output: Path) -> list[str]:
    return [
        sys.executable, "-m", "yolox.tools.export_onnx",
        "-f", str(exp), "-c", str(checkpoint),
        "--output-name", str(output), "--no-onnxsim",
    ]  # fmt: skip


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Trening YOLOX-s na tablicach i eksport ONNX.")
    parser.add_argument(
        "--data", type=Path, required=True, help="Zbiór COCO z prepare_plates_dataset."
    )
    parser.add_argument("--pretrained", type=Path, help="Wagi startowe yolox_s.pth (podaj sam).")
    parser.add_argument("--epochs", type=int, default=60)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--devices", type=int, default=1)
    parser.add_argument("--runs", type=Path, default=Path("runs"))
    parser.add_argument("--output", type=Path, default=Path("models/plates_yolox_s.onnx"))
    parser.add_argument("--export-only", type=Path, help="Tylko eksport z podanego checkpointu.")
    parser.add_argument("--dry-run", action="store_true", help="Wypisz polecenia i zakończ.")
    args = parser.parse_args(argv)
    check_data_dir(args.data)
    if args.epochs <= 0 or args.batch <= 0 or args.devices <= 0:
        print("--epochs, --batch i --devices muszą być dodatnie.", file=sys.stderr)
        return 1
    exp = args.runs / "plates_exp.py"
    write_exp(exp, args.data, args.runs, args.epochs)
    commands: list[list[str]] = []
    if args.export_only is None:
        if args.pretrained is None:
            print("Podaj --pretrained (yolox_s.pth) albo --export-only.", file=sys.stderr)
            return 1
        commands.append(train_command(exp, args.pretrained, args.batch, args.devices))
        checkpoint = args.runs / "plates" / "best_ckpt.pth"
    else:
        checkpoint = args.export_only
    args.output.parent.mkdir(parents=True, exist_ok=True)
    commands.append(export_command(exp, checkpoint, args.output))
    for command in commands:
        print(shlex.join(command))
        if not args.dry_run:
            subprocess.run(command, check=True, text=True, encoding="utf-8", errors="replace")  # noqa: S603
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
