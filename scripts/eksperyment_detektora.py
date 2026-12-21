#!/usr/bin/env python3
"""Eksperyment: czy SCRFD-10G jest lepszym detektorem twarzy niż YuNet 2023mar (docs/decyzje.md).

Nie zmienia `src/vision/detectors.py`: adapter SCRFD jest tylko tutaj. YuNet to klasa z repo
(`YuNetFaceDetector`), więc punkt odniesienia jest dokładnie tym, co działa w pipeline.
Wagi SCRFD leżą POZA repo (licencja: tylko badania niekomercyjne), ścieżka w `--scrfd-weights`
albo w zmiennej `SCRFD_ONNX`.

Warianty:
  a  jeden przebieg na obrazie przeskalowanym jak dziś (limit wysokości z profilu, potem 640x640)
  b  natywna rozdzielczość (tylko modele z dynamicznym wejściem; YuNet 2023mar ma stałe 640x640)
  c  kafelki 640 z zakładką 25% i przebiegiem globalnym (jak `kafelki640` w eksperyment_skala.py)

Dokładność (laptop, CPU; wynik jak w `run_detectors.py`, potem `eval_detections.py --protocol`):

    python scripts/eksperyment_detektora.py accuracy --model scrfd10g --variant c \\
        --dataset wider_face_val --limit 500 --out <plik.jsonl>

Koszt (komputer z RTX 3060 Ti, profil gpu; wymaga `onnxruntime-gpu`; NIE uruchamiać na laptopie):

    python scripts/eksperyment_detektora.py bench --device cuda --profile gpu \\
        --models yunet,scrfd10g --variants a,b,c --out-dir docs/pomiary

`bench` kończy się błędem, gdy żądane CUDA nie jest dostępne (żadnego cichego przejścia na CPU:
liczby z CPU w pliku `rtx3060ti` byłyby fałszywe). Pomiar: mediana i średnia ms/obraz po rozgrzewce
dla 720p, 1080p i 4K (jeden obraz z PP4AV/WIDER przeskalowany do rozmiaru), liczba kafelków,
VRAM szczytowy z `nvidia-smi` (całe GPU, minus stan przed wczytaniem modelu; arena ORT zawyża).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import statistics
import subprocess
import sys
import threading
import time
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "src"))
sys.path.insert(0, str(_ROOT / "scripts"))

from measure_common import install_probes  # noqa: E402

install_probes()


def _register_core_without_security() -> None:
    """W osobnym venv eksperymentu nie ma ``cryptography``; ``core/__init__`` ładuje security.

    Gdy pakiet jest dostępny (venv projektu), zostaje zwykły import. Inaczej rejestrujemy
    pakiet ``core`` bez ``__init__.py``, żeby ``core.config`` i ``core.types`` dało się wczytać.
    """
    try:
        import cryptography  # noqa: F401
    except ImportError:
        import types

        if "core" not in sys.modules:
            package = types.ModuleType("core")
            package.__file__ = str(_ROOT / "src" / "core" / "__init__.py")
            package.__path__ = [str(_ROOT / "src" / "core")]
            package.__package__ = "core"
            sys.modules["core"] = package


_register_core_without_security()

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import numpy.typing as npt  # noqa: E402
import run_detectors as rd  # noqa: E402

from core.config import ProfileConfig, load_profile  # noqa: E402
from core.types import Detection  # noqa: E402
from vision.detectors import YuNetFaceDetector, letterbox, limit_height  # noqa: E402
from vision.settings import TilesConfig, VisionSettings, load_vision_settings  # noqa: E402
from vision.tiling import run_passes  # noqa: E402

perf_logger = logging.getLogger("perf")
Frame = npt.NDArray[np.uint8]
FloatArray = npt.NDArray[np.float32]

MODELS = ("yunet", "scrfd10g")
VARIANTS = ("a", "b", "c")
TILES_640 = TilesConfig(enabled=True, size=640, overlap=0.25)
SCRFD_SIZE = 640
SCRFD_STRIDES = (8, 16, 32)
SCRFD_ANCHORS = 2
SCRFD_NMS_IOU = 0.4  # jak w insightface (nms_thresh)
RESOLUTIONS = {"720p": (1280, 720), "1080p": (1920, 1080), "4K": (3840, 2160)}
DEFAULT_INDEXES = {
    "wider_face_val": _ROOT / "data/samples/public/converted/wider_face_val/index.json",
    "pp4av": _ROOT / "data/samples/public/converted/pp4av/index.json",
}


class ScrfdFaceDetector:
    """SCRFD-10G (`det_10g.onnx` z paczki buffalo_l, dynamiczne wejście), dekoder bez `insightface`.

    Paczka buffalo_l zawiera wariant z punktami charakterystycznymi (9 wyjść: 3 mapy wyników,
    3 ramek jako odległości l,t,r,b w jednostkach kroku, 3 punktów). Punkty są ignorowane.
    Wejście: BGR → RGB, (x - 127,5) / 128. Kotwice: 2 na komórkę, kroki 8/16/32.
    """

    type = "face"
    is_stub = False

    def __init__(
        self,
        weights: Path,
        settings: VisionSettings,
        profile: ProfileConfig,
        variant: str,
    ) -> None:
        if variant not in VARIANTS:
            raise ValueError(f"Nieznany wariant: {variant}")
        self._weights = weights
        self._thr = settings.face_score_threshold
        self._max_height = profile.max_detection_resolution
        self._device = profile.device
        self._variant = variant
        self._tiles = TILES_640
        self._session: Any = None
        self._centers: dict[tuple[int, int, int], FloatArray] = {}
        self.last_tile_count = 0

    def session(self) -> Any:
        if self._session is None:
            import onnxruntime as ort

            available = ort.get_available_providers()
            if self._device == "cuda" and "CUDAExecutionProvider" in available:
                providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
            else:
                providers = ["CPUExecutionProvider"]
            started = time.perf_counter()
            options = ort.SessionOptions()
            options.log_severity_level = 3  # dynamiczne H/W: wycisz ostrzeżenia o kształcie wyjść
            self._session = ort.InferenceSession(
                str(self._weights), sess_options=options, providers=providers
            )
            perf_logger.info(
                "perf stage=load_model seconds=%.6f model=%s device=%s",
                time.perf_counter() - started,
                self._weights.name,
                self._device,
            )
        return self._session

    def providers(self) -> list[str]:
        return list(self.session().get_providers())

    def _run_blob(self, canvas: Frame) -> tuple[FloatArray, FloatArray]:
        """Jeden przebieg sieci na obrazie o bokach podzielnych przez 32 (piksele ``canvas``)."""
        height, width = canvas.shape[:2]
        blob = cv2.dnn.blobFromImage(
            canvas, 1.0 / 128.0, (width, height), (127.5, 127.5, 127.5), swapRB=True
        )
        session = self.session()
        outputs = session.run(None, {session.get_inputs()[0].name: blob})
        boxes: list[FloatArray] = []
        scores: list[FloatArray] = []
        for level, stride in enumerate(SCRFD_STRIDES):
            score = np.asarray(outputs[level], np.float32).reshape(-1)
            pred = np.asarray(outputs[level + len(SCRFD_STRIDES)], np.float32).reshape(-1, 4)
            keep = score >= self._thr
            if not keep.any():
                continue
            centers = self._anchor_centers(height // stride, width // stride, stride)
            pred = pred[keep] * stride
            centers = centers[keep]
            boxes.append(
                np.stack(
                    [
                        centers[:, 0] - pred[:, 0],
                        centers[:, 1] - pred[:, 1],
                        centers[:, 0] + pred[:, 2],
                        centers[:, 1] + pred[:, 3],
                    ],
                    axis=1,
                ).astype(np.float32)
            )
            scores.append(score[keep])
        if not boxes:
            return np.zeros((0, 4), np.float32), np.zeros(0, np.float32)
        return np.concatenate(boxes), np.concatenate(scores)

    def _anchor_centers(self, rows: int, cols: int, stride: int) -> FloatArray:
        key = (rows, cols, stride)
        cached = self._centers.get(key)
        if cached is None:
            xs, ys = np.meshgrid(np.arange(cols), np.arange(rows))
            grid = np.stack([xs, ys], axis=-1).astype(np.float32).reshape(-1, 2) * stride
            cached = np.repeat(grid, SCRFD_ANCHORS, axis=0)
            self._centers[key] = cached
        return cached

    def _infer_640(self, image: Frame) -> tuple[FloatArray, FloatArray]:
        """Obraz → letterbox 640x640 → ramki w pikselach ``image`` (jak YuNet)."""
        canvas, scale, _px, _py = letterbox(image, SCRFD_SIZE, 0)
        boxes, scores = self._run_blob(canvas)
        if len(boxes) == 0:
            return boxes, scores
        boxes = boxes / scale
        boxes[:, [0, 2]] = np.clip(boxes[:, [0, 2]], 0, image.shape[1])
        boxes[:, [1, 3]] = np.clip(boxes[:, [1, 3]], 0, image.shape[0])
        return boxes, scores

    def _infer_native(self, image: Frame) -> tuple[FloatArray, FloatArray]:
        """Obraz bez skalowania, dopełniony zerami (prawy/dolny brzeg) do wielokrotności 32."""
        height, width = image.shape[:2]
        pad_h = -height % 32
        pad_w = -width % 32
        canvas = cv2.copyMakeBorder(image, 0, pad_h, 0, pad_w, cv2.BORDER_CONSTANT, value=0)
        boxes, scores = self._run_blob(np.asarray(canvas, dtype=np.uint8))
        if len(boxes):
            boxes[:, [0, 2]] = np.clip(boxes[:, [0, 2]], 0, width)
            boxes[:, [1, 3]] = np.clip(boxes[:, [1, 3]], 0, height)
        return boxes, scores

    def detect(self, frame: Frame, t_ms: int = 0, full: bool = True) -> list[Detection]:
        height, width = frame.shape[:2]

        def global_pass(image: Frame) -> tuple[FloatArray, FloatArray]:
            if self._variant == "b":
                return self._infer_native(image)
            scaled = limit_height(image, self._max_height)
            boxes, scores = self._infer_640(scaled)
            if len(boxes):
                fx = width / scaled.shape[1]
                fy = height / scaled.shape[0]
                boxes = boxes * np.array([fx, fy, fx, fy], np.float32)
            return boxes, scores

        use_tiles = self._variant == "c"
        result = run_passes(
            frame,
            self._tiles,
            global_fn=global_pass,
            tile_fn=self._infer_640,
            intra_nms_iou=SCRFD_NMS_IOU,
            use_tiles=use_tiles,
        )
        self.last_tile_count = result.tiles
        return _to_detections(result.boxes, result.scores, width, height, t_ms)


def _to_detections(
    boxes: FloatArray, scores: FloatArray, width: int, height: int, t_ms: int
) -> list[Detection]:
    out: list[Detection] = []
    for index in range(len(boxes)):
        x1, x2 = (float(np.clip(boxes[index, k] / width, 0.0, 1.0)) for k in (0, 2))
        y1, y2 = (float(np.clip(boxes[index, k] / height, 0.0, 1.0)) for k in (1, 3))
        if x2 - x1 <= 0 or y2 - y1 <= 0:
            continue
        out.append(
            Detection(
                id=f"face_{t_ms}_{index:03d}",
                type="face",
                start_ms=t_ms,
                end_ms=t_ms,
                bbox=(x1, y1, x2 - x1, y2 - y1),
                track_id=None,
                confidence=float(scores[index]),
                label=None,
                status="auto",
            )
        )
    return out


def build_detector(
    model: str,
    variant: str,
    profile_name: str,
    device: str,
    min_conf: float,
    scrfd_weights: Path | None,
) -> Any:
    """Detektor wybranego modelu i wariantu. Wariant b dla YuNet: błąd (stałe wejście 640)."""
    if variant not in VARIANTS:
        raise SystemExit(f"Wariant: {', '.join(VARIANTS)}")
    profile = replace(load_profile(profile_name), device=device)
    settings = replace(
        load_vision_settings(profile_name),
        face_score_threshold=min_conf,
        plate_score_threshold=min_conf,
    )
    if model == "yunet":
        if variant == "b":
            raise SystemExit(
                "YuNet 2023mar ma stałe wejście 640x640: wariant b (natywna rozdzielczość) "
                "nie dotyczy tego modelu."
            )
        tiles = TILES_640 if variant == "c" else replace(settings.face_tiles, enabled=False)
        settings = replace(settings, face_tiles=tiles)
        return YuNetFaceDetector(settings, profile, profile_name)
    if model == "scrfd10g":
        weights = scrfd_weights or (
            Path(os.environ["SCRFD_ONNX"]) if "SCRFD_ONNX" in os.environ else None
        )
        if weights is None or not weights.is_file():
            raise SystemExit(
                "Podaj --scrfd-weights (albo SCRFD_ONNX): plik det_10g.onnx poza repo."
            )
        return ScrfdFaceDetector(weights, settings, profile, variant)
    raise SystemExit(f"Model: {', '.join(MODELS)}")


# --- dokładność -------------------------------------------------------------------------


def cmd_accuracy(args: argparse.Namespace) -> int:
    index_path = args.index or DEFAULT_INDEXES[args.dataset]
    index = json.loads(index_path.read_text(encoding="utf-8"))
    items = rd.select_images(index, args.split, args.limit, args.seed)
    detector = build_detector(
        args.model, args.variant, args.profile, args.device, args.min_conf, args.scrfd_weights
    )
    meta = {
        "dataset": index.get("dataset"),
        "profile": args.profile,
        "device": args.device,
        "model": args.model,
        "variant": args.variant,
        "detectors": ["face"],
        "min_conf": args.min_conf,
        "split": args.split,
        "limit": args.limit,
        "seed": args.seed,
    }
    old_meta, done = rd.read_results(args.out)
    if old_meta is not None and old_meta != meta:
        print("Plik wyników ma inne ustawienia.", file=sys.stderr)
        return 1
    loader = rd.ImageLoader(Path(index["dataset_dir"]))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    try:
        with args.out.open("a", encoding="utf-8") as out:
            if old_meta is None:
                out.write(json.dumps({"_meta": meta}, ensure_ascii=False) + "\n")
            print(
                f"{args.model}/{args.variant}: {len(items)} obrazów, gotowych {len(done)}",
                flush=True,
            )
            stats = rd.process_images(
                items,
                loader,
                {"face": detector},
                out,
                done=done,
                progress_every=args.progress_every,
            )
    finally:
        loader.close()
    print(f"Zrobiono {stats['gotowe']} obrazów w {stats['czas_s']} s, błędy: {stats['bledy']}")
    return 0


# --- koszt (RTX) ------------------------------------------------------------------------


class VramSampler:
    """Wątek odpytujący `nvidia-smi` o zajętą pamięć GPU (MiB); szczyt minus stan początkowy."""

    def __init__(self, interval_s: float = 0.1) -> None:
        self._interval = interval_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self.baseline_mib = self.read()
        self.peak_mib = self.baseline_mib

    @staticmethod
    def read() -> int:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        return int(out.stdout.strip().splitlines()[0])

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.peak_mib = max(self.peak_mib, self.read())
            except (OSError, subprocess.CalledProcessError, ValueError):
                pass
            self._stop.wait(self._interval)

    def __enter__(self) -> VramSampler:
        self._thread.start()
        return self

    def __exit__(self, *_exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=2)
        self.peak_mib = max(self.peak_mib, self.read())

    @property
    def peak_delta_mib(self) -> int:
        return self.peak_mib - self.baseline_mib


def _source_frame(path: Path | None) -> Frame:
    if path is None:
        for dataset in ("pp4av", "wider_face_val"):
            index_path = DEFAULT_INDEXES[dataset]
            if index_path.is_file():
                index = json.loads(index_path.read_text(encoding="utf-8"))
                item = next(i for i in index["images"] if i["objects"].get("face"))
                image = rd.ImageLoader(Path(index["dataset_dir"])).load(item["image"])
                if image is not None:
                    return np.asarray(image, dtype=np.uint8)
        raise SystemExit("Brak obrazu źródłowego: podaj --image.")
    image = cv2.imread(str(path))
    if image is None:
        raise SystemExit(f"Nie udało się wczytać {path.name}.")
    return np.asarray(image, dtype=np.uint8)


def _stats(samples_ms: list[float]) -> dict[str, float]:
    return {
        "median_ms": round(statistics.median(samples_ms), 2),
        "mean_ms": round(statistics.fmean(samples_ms), 2),
        "min_ms": round(min(samples_ms), 2),
        "max_ms": round(max(samples_ms), 2),
    }


def cmd_bench(args: argparse.Namespace) -> int:
    if args.device == "cuda":
        import onnxruntime as ort

        if "CUDAExecutionProvider" not in ort.get_available_providers():
            print(
                "CUDA niedostępna w onnxruntime (zainstaluj onnxruntime-gpu). "
                "Pomiar kosztu na CPU nie jest pomiarem dla RTX, więc przerywam.",
                file=sys.stderr,
            )
            return 2
        try:
            VramSampler.read()
        except (OSError, subprocess.CalledProcessError):
            print("Brak nvidia-smi: nie zmierzę VRAM, przerywam.", file=sys.stderr)
            return 2
    source = _source_frame(args.image)
    results: list[dict[str, Any]] = []
    for model in args.models.split(","):
        for variant in args.variants.split(","):
            if model == "yunet" and variant == "b":
                continue  # stałe wejście 640x640
            with VramSampler() as vram:
                detector = build_detector(
                    model, variant, args.profile, args.device, args.min_conf, args.scrfd_weights
                )
                for name, (w, h) in RESOLUTIONS.items():
                    frame = np.asarray(cv2.resize(source, (w, h)), dtype=np.uint8)
                    for _ in range(args.warmup):
                        detector.detect(frame, 0)
                    samples: list[float] = []
                    for _ in range(args.repeat):
                        t0 = time.perf_counter()
                        faces = detector.detect(frame, 0)
                        samples.append((time.perf_counter() - t0) * 1000)
                    session = (
                        detector.session()
                        if hasattr(detector, "session")
                        else detector._session.get()
                    )
                    row = {
                        "model": model,
                        "variant": variant,
                        "resolution": name,
                        "tiles": getattr(detector, "last_tile_count", 0),
                        "faces": len(faces),
                        "providers": list(session.get_providers()),
                        **_stats(samples),
                    }
                    perf_logger.info(
                        "perf stage=bench_face model=%s variant=%s resolution=%s median_ms=%.2f",
                        model,
                        variant,
                        name,
                        row["median_ms"],
                    )
                    results.append(row)
                    print(row, flush=True)
            for row in results:
                if row["model"] == model and row["variant"] == variant:
                    row["vram_peak_delta_mib"] = vram.peak_delta_mib
    report = {
        "date": date.today().isoformat(),
        "machine": args.machine,
        "profile": args.profile,
        "device": args.device,
        "min_conf": args.min_conf,
        "warmup": args.warmup,
        "repeat": args.repeat,
        "source_frame": "pierwszy obraz z twarzą ze zbioru, przeskalowany do rozmiaru (cv2.resize)",
        "vram_note": "szczyt z nvidia-smi dla całego GPU minus stan przed wczytaniem modelu; "
        "arena ORT zawyża wartość",
        "rows": results,
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{date.today().isoformat()}_{args.machine}_detektor_koszt"
    (args.out_dir / f"{stem}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    lines = [
        f"# Koszt detektorów twarzy ({args.machine}, profil {args.profile}, {args.device})",
        "",
        "| model | wariant | rozdzielczość | kafelki | mediana ms | średnia ms | VRAM szczyt MiB |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in results:
        lines.append(
            f"| {r['model']} | {r['variant']} | {r['resolution']} | {r['tiles']} | "
            f"{r['median_ms']} | {r['mean_ms']} | {r.get('vram_peak_delta_mib', 'n/d')} |"
        )
    (args.out_dir / f"{stem}.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
    )
    print(f"Zapisano {stem}.json/.md w {args.out_dir}")
    return 0


# --- podsumowanie -----------------------------------------------------------------------


def _cell(result: dict[str, Any], scope: str, size: str, metric: str) -> dict[str, Any]:
    cells: dict[str, Any] = result[scope]["typy"]["face"][size][metric]
    return cells


def _f1(recall: float, precision: float) -> float:
    return 2 * recall * precision / (recall + precision) if recall + precision > 0 else 0.0


def cmd_summary(args: argparse.Namespace) -> int:
    """Tabela wyników z plików JSONL (bez ponownej detekcji).

    Próg ufności każdej pary model/wariant wybierany na części `dev` próbki WIDER (maks. F1 dla
    twarzy ≥ 32 px, IoU 0,5) i ten sam próg stosowany do WIDER (razem, dev, test) i PP4AV dev.
    """
    import eval_detections as ed

    thresholds = [float(t) for t in args.thresholds.split(",")]
    size_w = f"wysokość ≥ {args.wider_min_px:g} px"
    size_p = f"wysokość ≥ {args.pp4av_min_px:g} px"
    slices = ed.build_slices((args.wider_min_px, args.pp4av_min_px))

    def protocol(path: Path, index: Path, conf: float) -> dict[str, Any]:
        results = ed.load_jsonl_results(path)
        scopes, _skipped = ed.evaluate_protocol(index, results, min_conf=conf, iou_threshold=0.5)
        out: dict[str, Any] = ed.protocol_result(scopes, slices, coverage_min=0.5)
        return out

    rows: list[dict[str, Any]] = []
    for config in args.configs.split(","):
        model, variant = config.split(":")
        wider = args.dir / f"{args.wider_prefix}_{model}_{variant}.jsonl"
        pp4av = args.dir / f"{args.pp4av_prefix}_{model}_{variant}.jsonl"
        if not wider.is_file():
            print(f"Brak {wider.name}, pomijam {config}", file=sys.stderr)
            continue
        grid: dict[float, dict[str, Any]] = {}
        for conf in thresholds:
            grid[conf] = protocol(wider, DEFAULT_INDEXES["wider_face_val"], conf)
        best = max(
            thresholds,
            key=lambda c: _f1(
                _cell(grid[c], "dev", size_w, "recall_iou")["wartosc"],
                _cell(grid[c], "dev", size_w, "precision_iou")["wartosc"],
            ),
        )
        row: dict[str, Any] = {
            "model": model,
            "variant": variant,
            "threshold_dev_maxF1": best,
            "wider": {
                scope: {
                    "recall": _cell(grid[best], scope, size_w, "recall_iou"),
                    "precision": _cell(grid[best], scope, size_w, "precision_iou"),
                    "recall_pokrycie": _cell(grid[best], scope, size_w, "recall_pokrycie"),
                }
                for scope in ("dev", "test", "razem")
            },
            "wider_siatka_progow": {
                str(c): {
                    "dev_recall": _cell(grid[c], "dev", size_w, "recall_iou")["wartosc"],
                    "dev_precision": _cell(grid[c], "dev", size_w, "precision_iou")["wartosc"],
                    "razem_recall": _cell(grid[c], "razem", size_w, "recall_iou")["wartosc"],
                }
                for c in thresholds
            },
        }
        if pp4av.is_file():
            res = protocol(pp4av, DEFAULT_INDEXES["pp4av"], best)
            row["pp4av_dev"] = {
                "recall": _cell(res, "dev", size_p, "recall_iou"),
                "precision": _cell(res, "dev", size_p, "precision_iou"),
                "recall_pokrycie": _cell(res, "dev", size_p, "recall_pokrycie"),
                "recall_wszystkie_rozmiary": _cell(
                    res, "dev", "wszystkie rozmiary (drugorzędny)", "recall_iou"
                ),
            }
        rows.append(row)
        print(f"{config}: próg {best}", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"date": date.today().isoformat(), "rows": rows}, ensure_ascii=False, indent=2)
        + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(
        "| model | wariant | próg (dev, max F1) | recall ≥ 32 px WIDER | "
        "recall ≥ 24 px PP4AV dev | precision WIDER | precision PP4AV dev |"
    )
    print("|---|---|---|---|---|---|---|")
    for row in rows:
        wider_r = row["wider"]["razem"]["recall"]
        wider_p = row["wider"]["razem"]["precision"]
        pp = row.get("pp4av_dev")
        pp_r = "n/d" if pp is None else f"{pp['recall']['wartosc'] * 100:.1f}%"
        pp_p = "n/d" if pp is None else f"{pp['precision']['wartosc'] * 100:.1f}%"
        print(
            f"| {row['model']} | {row['variant']} | {row['threshold_dev_maxF1']} | "
            f"{wider_r['wartosc'] * 100:.1f}% ({wider_r['k']}/{wider_r['n']}) | {pp_r} | "
            f"{wider_p['wartosc'] * 100:.1f}% | {pp_p} |"
        )
    print(f"Zapisano {args.out}")
    return 0


# --- CLI --------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--profile", default="gpu")
    common.add_argument("--min-conf", type=float, default=0.05)
    common.add_argument("--scrfd-weights", type=Path, default=None)

    acc = sub.add_parser("accuracy", parents=[common], help="detekcja na zbiorze → JSONL")
    acc.add_argument("--model", choices=MODELS, required=True)
    acc.add_argument("--variant", choices=VARIANTS, required=True)
    acc.add_argument("--dataset", choices=sorted(DEFAULT_INDEXES), required=True)
    acc.add_argument("--index", type=Path, default=None)
    acc.add_argument("--split", default="all", choices=["dev", "test", "all"])
    acc.add_argument("--limit", type=int, default=None)
    acc.add_argument("--seed", type=int, default=42)
    acc.add_argument("--device", default="cpu", choices=["cpu", "cuda"])
    acc.add_argument("--progress-every", type=int, default=25)
    acc.add_argument("--out", type=Path, required=True)
    acc.set_defaults(func=cmd_accuracy)

    bench = sub.add_parser("bench", parents=[common], help="koszt: ms/obraz i VRAM (RTX)")
    bench.add_argument("--models", default="yunet,scrfd10g")
    bench.add_argument("--variants", default="a,b,c")
    bench.add_argument("--device", default="cuda", choices=["cpu", "cuda"])
    bench.add_argument("--machine", default="rtx3060ti")
    bench.add_argument("--image", type=Path, default=None)
    bench.add_argument("--warmup", type=int, default=5)
    bench.add_argument("--repeat", type=int, default=30)
    bench.add_argument("--out-dir", type=Path, default=_ROOT / "docs" / "pomiary")
    bench.set_defaults(func=cmd_bench)

    summ = sub.add_parser("summary", help="próg z dev + wyniki z plików JSONL → JSON")
    summ.add_argument("--dir", type=Path, required=True)
    summ.add_argument("--wider-prefix", default="wider500")
    summ.add_argument("--pp4av-prefix", default="pp4av_dev")
    summ.add_argument("--configs", default="yunet:a,scrfd10g:a,scrfd10g:b,yunet:c,scrfd10g:c")
    summ.add_argument("--thresholds", default="0.05,0.1,0.2,0.3,0.4,0.5,0.6,0.7,0.8")
    summ.add_argument("--wider-min-px", type=float, default=32)
    summ.add_argument("--pp4av-min-px", type=float, default=24)
    summ.add_argument("--out", type=Path, required=True)
    summ.set_defaults(func=cmd_summary)
    return parser


def main(argv: list[str] | None = None) -> int:
    from measure_common import emit_actual_profile, install_probes

    install_probes()
    args = _parser().parse_args(argv)
    requested = getattr(args, "profile", None) or getattr(args, "device", "nieznany")
    emit_actual_profile(str(requested))
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
