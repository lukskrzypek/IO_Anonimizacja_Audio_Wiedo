"""Detektory twarzy (YuNet), tablic (YOLOX-s) i tekstu (PP-OCRv3 DB) na ONNX Runtime.

Wspólny interfejs ``Detector``: klatka BGR (``numpy``, ``uint8``, H×W×3) na wejściu,
lista ``Detection`` (CONTRACTS.md sekcja 2) na wyjściu, ramka znormalizowana 0–1
względem pełnej klatki. Modele ładują się leniwie i raz. Urządzenie i rozdzielczość
detekcji pochodzą z profilu, progi z sekcji ``vision`` w ``config/profiles.yaml``.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

import numpy as np
import numpy.typing as npt

from core.config import DEFAULT_PROFILE, ENV_PROFILE, ProfileConfig, load_profile
from core.types import Detection
from vision.settings import VisionSettings, load_vision_settings

perf_logger = logging.getLogger("perf")
logger = logging.getLogger(__name__)

Frame = npt.NDArray[np.uint8]
FloatArray = npt.NDArray[np.float32]

_YUNET_SIZE = 640
_YUNET_STRIDES = (8, 16, 32)


class Detector(Protocol):
    """Interfejs detektora jednej klatki."""

    type: str

    def detect(self, frame: Frame, t_ms: int = 0) -> list[Detection]:
        """Zwraca wykrycia w klatce z chwili ``t_ms``. ``bbox`` = ``[x, y, w, h]`` w 0–1."""
        ...


# --- wspólne funkcje pomocnicze -------------------------------------------------


def _check_frame(frame: Frame) -> None:
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[2] != 3:
        raise ValueError("Klatka musi być tablicą H×W×3 (BGR).")
    if frame.shape[0] < 2 or frame.shape[1] < 2:
        raise ValueError("Klatka jest za mała.")


def limit_height(frame: Frame, max_height: int) -> Frame:
    """Zmniejsza klatkę, gdy jest wyższa niż ``max_height`` (parametr profilu)."""
    import cv2

    height, width = frame.shape[:2]
    if height <= max_height:
        return frame
    scale = max_height / height
    resized = cv2.resize(
        frame, (max(1, round(width * scale)), max_height), interpolation=cv2.INTER_AREA
    )
    return np.asarray(resized, dtype=np.uint8)


def letterbox(frame: Frame, size: int, pad_value: int) -> tuple[Frame, float, int, int]:
    """Skaluje z zachowaniem proporcji do ``size``×``size``. Zwraca obraz, skalę i przesunięcia."""
    import cv2

    height, width = frame.shape[:2]
    scale = min(size / height, size / width)
    new_w = max(1, round(width * scale))
    new_h = max(1, round(height * scale))
    resized = cv2.resize(frame, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((size, size, 3), pad_value, dtype=np.uint8)
    canvas[:new_h, :new_w] = resized
    return canvas, scale, 0, 0


def nms(boxes: FloatArray, scores: FloatArray, iou_threshold: float) -> list[int]:
    """NMS na ramkach ``x1, y1, x2, y2``. Zwraca indeksy od najpewniejszej."""
    if len(boxes) == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size > 0:
        best = int(order[0])
        keep.append(best)
        rest = order[1:]
        if rest.size == 0:
            break
        inter_w = np.maximum(0.0, np.minimum(x2[best], x2[rest]) - np.maximum(x1[best], x1[rest]))
        inter_h = np.maximum(0.0, np.minimum(y2[best], y2[rest]) - np.maximum(y1[best], y1[rest]))
        inter = inter_w * inter_h
        union = areas[best] + areas[rest] - inter
        iou = np.where(union > 0, inter / np.maximum(union, 1e-9), 0.0)
        order = rest[iou <= iou_threshold]
    return keep


def _providers(device: str) -> list[str]:
    """Lista providerów ORT. ``cuda`` z fallbackiem na CPU, gdy CUDA jest niedostępna."""
    import onnxruntime as ort

    available = set(ort.get_available_providers())
    if device == "cuda":
        if "CUDAExecutionProvider" in available:
            return ["CUDAExecutionProvider", "CPUExecutionProvider"]
        logger.warning("Profil żąda CUDA, ale jej brak: używam CPU.")
    return ["CPUExecutionProvider"]


class _LazySession:
    """Sesja ONNX Runtime tworzona przy pierwszym użyciu, raz."""

    def __init__(self, model_path: Path, device: str) -> None:
        self._path = model_path
        self._device = device
        self._session: Any = None

    def get(self) -> Any:
        if self._session is None:
            import onnxruntime as ort

            started = time.perf_counter()
            self._session = ort.InferenceSession(
                str(self._path), providers=_providers(self._device)
            )
            perf_logger.info(
                "perf stage=load_model seconds=%.6f model=%s device=%s",
                time.perf_counter() - started,
                self._path.name,
                self._device,
            )
        return self._session


def _to_detections(
    kind: str,
    boxes_px: FloatArray,
    scores: FloatArray,
    width: int,
    height: int,
    t_ms: int,
) -> list[Detection]:
    """Ramki w pikselach klatki → ``Detection`` ze znormalizowanym ``bbox``."""
    result: list[Detection] = []
    for index in range(len(boxes_px)):
        x1 = float(np.clip(boxes_px[index, 0] / width, 0.0, 1.0))
        y1 = float(np.clip(boxes_px[index, 1] / height, 0.0, 1.0))
        x2 = float(np.clip(boxes_px[index, 2] / width, 0.0, 1.0))
        y2 = float(np.clip(boxes_px[index, 3] / height, 0.0, 1.0))
        if x2 - x1 <= 0 or y2 - y1 <= 0:
            continue
        result.append(
            Detection(
                id=f"{kind}_{t_ms}_{index:03d}",
                type=kind,
                start_ms=t_ms,
                end_ms=t_ms,
                bbox=(x1, y1, x2 - x1, y2 - y1),
                track_id=None,
                confidence=float(scores[index]),
                label=None,
                status="auto",
            )
        )
    return result


# --- twarze: YuNet ------------------------------------------------------------------


class YuNetFaceDetector:
    """Detektor twarzy YuNet (OpenCV Zoo, ``..._2023mar.onnx``, wejście 640×640).

    Plik ma stałe wejście, więc klatka większa niż 1080p (dłuższy bok ≥ ``face_tiling_min_side``)
    idzie też w kafelkach, tak jak tablice. Inaczej mała twarz po zmniejszeniu do 640 px
    spada poniżej zakresu modelu (ok. 10 px).
    """

    type = "face"

    def __init__(self, settings: VisionSettings, profile: ProfileConfig, profile_name: str) -> None:
        self._settings = settings
        self._max_height = profile.max_detection_resolution
        self._profile_name = profile_name
        self._session = _LazySession(settings.face_model_path, profile.device)
        self._device = profile.device

    def detect(self, frame: Frame, t_ms: int = 0) -> list[Detection]:
        _check_frame(frame)
        started = time.perf_counter()
        height, width = frame.shape[:2]
        scaled = limit_height(frame, self._max_height)
        factor_x = width / scaled.shape[1]
        factor_y = height / scaled.shape[0]
        boxes, scores = self._infer(scaled)
        boxes_list = [boxes * np.array([factor_x, factor_y, factor_x, factor_y], np.float32)]
        scores_list = [scores]
        tiles = 0
        if self._use_tiling(width, height):
            for x0, y0, x1, y1 in tile_grid(
                width, height, self._settings.face_tile_size, self._settings.face_tile_overlap
            ):
                tile_boxes, tile_scores = self._infer(frame[y0:y1, x0:x1])
                boxes_list.append(tile_boxes + np.array([x0, y0, x0, y0], np.float32))
                scores_list.append(tile_scores)
                tiles += 1
        all_boxes = np.concatenate(boxes_list)
        all_scores = np.concatenate(scores_list)
        keep = nms(all_boxes, all_scores, self._settings.face_nms_iou)
        detections = _to_detections("face", all_boxes[keep], all_scores[keep], width, height, t_ms)
        elapsed = time.perf_counter() - started
        perf_logger.info(
            "perf stage=detect_face seconds=%.6f profile=%s device=%s width=%d height=%d "
            "tiles=%d faces=%d ms_per_frame=%.3f",
            elapsed,
            self._profile_name,
            self._device,
            width,
            height,
            tiles,
            len(detections),
            elapsed * 1000,
        )
        return detections

    def _use_tiling(self, width: int, height: int) -> bool:
        mode = self._settings.face_tiling
        if mode == "off":
            return False
        if mode == "on":
            return True
        return max(width, height) >= self._settings.face_tiling_min_side

    def _infer(self, image: Frame) -> tuple[FloatArray, FloatArray]:
        """Jeden przebieg 640×640. Ramki ``x1, y1, x2, y2`` w pikselach ``image``."""
        canvas, scale, _pad_x, _pad_y = letterbox(image, _YUNET_SIZE, 0)
        blob = canvas.transpose(2, 0, 1)[None].astype(np.float32)
        session = self._session.get()
        outputs = session.run(None, {session.get_inputs()[0].name: blob})
        boxes, scores = self._decode(outputs)
        if len(boxes) == 0:
            return boxes, scores
        boxes = boxes / scale
        boxes[:, [0, 2]] = np.clip(boxes[:, [0, 2]], 0, image.shape[1])
        boxes[:, [1, 3]] = np.clip(boxes[:, [1, 3]], 0, image.shape[0])
        return boxes, scores

    def _decode(self, outputs: list[Any]) -> tuple[FloatArray, FloatArray]:
        all_boxes: list[FloatArray] = []
        all_scores: list[FloatArray] = []
        for level, stride in enumerate(_YUNET_STRIDES):
            cls = np.clip(outputs[level][0, :, 0], 0.0, 1.0)
            obj = np.clip(outputs[level + 3][0, :, 0], 0.0, 1.0)
            bbox = outputs[level + 6][0]
            cols = _YUNET_SIZE // stride
            index = np.arange(bbox.shape[0])
            col = index % cols
            row = index // cols
            cx = (col + bbox[:, 0]) * stride
            cy = (row + bbox[:, 1]) * stride
            w = np.exp(bbox[:, 2]) * stride
            h = np.exp(bbox[:, 3]) * stride
            score = np.sqrt(cls * obj)
            mask = score >= self._settings.face_score_threshold
            boxes = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
            all_boxes.append(boxes[mask].astype(np.float32))
            all_scores.append(score[mask].astype(np.float32))
        return np.concatenate(all_boxes), np.concatenate(all_scores)


# --- tablice: YOLOX-s ---------------------------------------------------------------


def tile_grid(
    width: int, height: int, tile: int, overlap: float
) -> list[tuple[int, int, int, int]]:
    """Kafelki ``(x0, y0, x1, y1)`` o boku ``tile`` z zakładką ``overlap``, pokrywają klatkę."""
    if width <= tile and height <= tile:
        return [(0, 0, width, height)]
    step = max(1, round(tile * (1.0 - overlap)))

    def starts(length: int) -> list[int]:
        if length <= tile:
            return [0]
        values = list(range(0, length - tile, step))
        values.append(length - tile)
        return values

    return [
        (x0, y0, min(x0 + tile, width), min(y0 + tile, height))
        for y0 in starts(height)
        for x0 in starts(width)
    ]


class PlateBackend(Protocol):
    """Minimalny interfejs detektora z ``open_image_models`` (``predict`` jednego obrazu BGR)."""

    def predict(self, images: Any) -> Any: ...


class PlateDetector:
    """Detektor tablic: YOLOv9 end2end z pakietu ``open-image-models`` (A3.4).

    Wagi ONNX (``plate_model_path``) pobiera ``scripts/download_models.py``; pakiet jest w extra
    ``plates``. Sesją ONNX Runtime zarządza pakiet, ale providery wybiera profil (``cuda`` z
    fallbackiem na CPU). Gdy brak wag albo pakietu, ``is_stub`` jest prawdą i ``detect`` zwraca
    pustą listę z ostrzeżeniem (nie jest to cichy sukces: pipeline dodaje ``plates_inactive``).

    ``backend_factory`` służy testom (atrapa backendu, oznaczona w teście ``# ATRAPA``).
    """

    type = "plate"

    def __init__(
        self,
        settings: VisionSettings,
        profile: ProfileConfig,
        profile_name: str,
        backend_factory: Callable[[], PlateBackend] | None = None,
    ) -> None:
        self._settings = settings
        self._max_height = profile.max_detection_resolution
        self._profile_name = profile_name
        self._device = profile.device
        self._factory = backend_factory
        self._backend: PlateBackend | None = None
        self._warned = False

    @property
    def is_stub(self) -> bool:
        """Prawda, gdy brak pliku wag albo pakietu ``open-image-models`` (atrapa)."""
        return not self._reason_ready()[0]

    def _reason_ready(self) -> tuple[bool, str]:
        if not self._settings.plate_model_path.is_file():
            return False, f"brak wag {self._settings.plate_model_path.name}"
        if self._factory is None and not _package_available():
            return False, "brak pakietu open-image-models (extra `plates`)"
        return True, ""

    def _load(self) -> PlateBackend:
        if self._backend is None:
            started = time.perf_counter()
            if self._factory is not None:
                self._backend = self._factory()
            else:
                from open_image_models import create_detector

                self._backend = create_detector(
                    self._settings.plate_model_path,
                    backend="yolo_v9",
                    class_labels=("License Plate",),
                    conf_thresh=self._settings.plate_score_threshold,
                    providers=_providers(self._device),
                )
            perf_logger.info(
                "perf stage=load_model seconds=%.6f model=%s device=%s",
                time.perf_counter() - started,
                self._settings.plate_model_path.name,
                self._device,
            )
        return self._backend

    def detect(self, frame: Frame, t_ms: int = 0) -> list[Detection]:
        _check_frame(frame)
        ready, reason = self._reason_ready()
        if not ready:
            if not self._warned:
                logger.warning(
                    "ATRAPA detektora tablic: %s, zwracam puste wyniki (tablice NIE są wykrywane).",
                    reason,
                )
                self._warned = True
            return []
        started = time.perf_counter()
        height, width = frame.shape[:2]
        boxes_list: list[FloatArray] = []
        scores_list: list[FloatArray] = []
        # przebieg globalny na klatce zmniejszonej do rozdzielczości detekcji
        scaled = limit_height(frame, self._max_height)
        factor_x = width / scaled.shape[1]
        factor_y = height / scaled.shape[0]
        boxes, scores = self._infer(scaled)
        boxes_list.append(boxes * np.array([factor_x, factor_y, factor_x, factor_y], np.float32))
        scores_list.append(scores)
        tiles = 0
        if self._use_tiling(width, height):
            for x0, y0, x1, y1 in tile_grid(
                width, height, self._settings.plate_tile_size, self._settings.plate_tile_overlap
            ):
                tile_boxes, tile_scores = self._infer(frame[y0:y1, x0:x1])
                boxes_list.append(tile_boxes + np.array([x0, y0, x0, y0], np.float32))
                scores_list.append(tile_scores)
                tiles += 1
        all_boxes = np.concatenate(boxes_list)
        all_scores = np.concatenate(scores_list)
        keep = nms(all_boxes, all_scores, self._settings.plate_nms_iou)
        detections = _to_detections("plate", all_boxes[keep], all_scores[keep], width, height, t_ms)
        perf_logger.info(
            "perf stage=detect_plate seconds=%.6f profile=%s device=%s width=%d height=%d "
            "tiles=%d plates=%d",
            time.perf_counter() - started,
            self._profile_name,
            self._device,
            width,
            height,
            tiles,
            len(detections),
        )
        return detections

    def _use_tiling(self, width: int, height: int) -> bool:
        mode = self._settings.plate_tiling
        if mode == "off":
            return False
        if mode == "on":
            return True
        return max(width, height) >= self._settings.plate_tiling_min_side

    def _infer(self, image: Frame) -> tuple[FloatArray, FloatArray]:
        """Jeden przebieg modelu. Zwraca ramki ``x1, y1, x2, y2`` w pikselach ``image``."""
        results = self._load().predict(np.ascontiguousarray(image))
        threshold = self._settings.plate_score_threshold
        height, width = image.shape[:2]
        boxes: list[list[float]] = []
        scores: list[float] = []
        for item in results:
            score = float(item.confidence)
            if score < threshold:
                continue
            box = item.bounding_box
            x1, y1 = max(0.0, float(box.x1)), max(0.0, float(box.y1))
            x2, y2 = min(float(width), float(box.x2)), min(float(height), float(box.y2))
            if x2 > x1 and y2 > y1:
                boxes.append([x1, y1, x2, y2])
                scores.append(score)
        return np.array(boxes, dtype=np.float32).reshape(-1, 4), np.array(scores, dtype=np.float32)


def _package_available() -> bool:
    import importlib.util

    return importlib.util.find_spec("open_image_models") is not None


# --- tekst w kadrze: PP-OCRv3 (DBNet), sam detektor ---------------------------------

_DB_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)  # ImageNet, RGB
_DB_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)
_DB_STRIDE = 32  # wymiary wejścia muszą być wielokrotnością 32
_DB_MAX_CANDIDATES = 1000


def db_postprocess(
    prob: FloatArray,
    thresh: float,
    box_thresh: float,
    unclip_ratio: float,
    min_box_px: int,
) -> tuple[FloatArray, FloatArray]:
    """Mapa prawdopodobieństwa DB → prostokąty ``x1, y1, x2, y2`` (piksele mapy) i pewności.

    Binaryzacja, kontury zewnętrzne, średnia pewność w konturze, potem rozszerzenie o
    ``area * unclip_ratio / perimeter`` (jak w DB: mapa jest „skurczona” względem tekstu).
    Maska to prostokąt, więc wielokąta nie rozszerzamy osobno (bez ``pyclipper``).
    """
    import cv2

    height, width = prob.shape
    bitmap = (prob > thresh).astype(np.uint8)
    contours, _ = cv2.findContours(bitmap, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes: list[list[float]] = []
    scores: list[float] = []
    for contour in contours[:_DB_MAX_CANDIDATES]:
        x, y, w, h = cv2.boundingRect(contour)
        if w < 1 or h < 1:
            continue
        mask = np.zeros((h, w), dtype=np.uint8)
        cv2.fillPoly(mask, [contour - np.array([x, y])], 1)
        region = prob[y : y + h, x : x + w][mask > 0]
        if region.size == 0:
            continue
        score = float(region.mean())
        if score < box_thresh:
            continue
        grow = w * h * unclip_ratio / (2.0 * (w + h))
        x1 = max(0.0, x - grow)
        y1 = max(0.0, y - grow)
        x2 = min(float(width), x + w + grow)
        y2 = min(float(height), y + h + grow)
        if min(x2 - x1, y2 - y1) < min_box_px:
            continue
        boxes.append([x1, y1, x2, y2])
        scores.append(score)
    return np.array(boxes, dtype=np.float32).reshape(-1, 4), np.array(scores, dtype=np.float32)


class DbTextDetector:
    """Detektor bloków tekstu (PP-OCRv3 DB z ``opencv_zoo``, ONNX Runtime). Bez rozpoznawania.

    Zwraca tylko położenie bloków (``Detection`` typu ``text``); treści nie czytamy i nie logujemy.
    Klatka większa niż ``text_tiling_min_side`` idzie też w kafelkach (mały tekst na 4K).

    # ATRAPA: bez pliku modelu (``text_model_path``) ``detect`` zwraca pustą listę i raz loguje
    ostrzeżenie; ``is_stub`` jest wtedy prawdą.
    """

    type = "text"

    def __init__(self, settings: VisionSettings, profile: ProfileConfig, profile_name: str) -> None:
        self._settings = settings
        self._profile_name = profile_name
        self._device = profile.device
        self._session = _LazySession(settings.text_model_path, profile.device)
        self._warned = False

    @property
    def is_stub(self) -> bool:
        return not self._settings.text_model_path.is_file()

    def detect(self, frame: Frame, t_ms: int = 0) -> list[Detection]:
        _check_frame(frame)
        if self.is_stub:
            if not self._warned:
                logger.warning(
                    "ATRAPA detektora tekstu: brak modelu %s, zwracam puste wyniki "
                    "(tekst NIE jest wykrywany).",
                    self._settings.text_model_path.name,
                )
                self._warned = True
            return []
        started = time.perf_counter()
        height, width = frame.shape[:2]
        boxes_list: list[FloatArray] = []
        scores_list: list[FloatArray] = []
        boxes, scores = self._infer(frame)
        boxes_list.append(boxes)
        scores_list.append(scores)
        tiles = 0
        if self._use_tiling(width, height):
            for x0, y0, x1, y1 in tile_grid(
                width, height, self._settings.text_tile_size, self._settings.text_tile_overlap
            ):
                tile_boxes, tile_scores = self._infer(frame[y0:y1, x0:x1])
                boxes_list.append(tile_boxes + np.array([x0, y0, x0, y0], np.float32))
                scores_list.append(tile_scores)
                tiles += 1
        detections = _to_detections(
            "text", np.concatenate(boxes_list), np.concatenate(scores_list), width, height, t_ms
        )
        perf_logger.info(
            "perf stage=detect_text seconds=%.6f profile=%s device=%s width=%d height=%d "
            "tiles=%d blocks=%d ms_per_frame=%.3f",
            time.perf_counter() - started,
            self._profile_name,
            self._device,
            width,
            height,
            tiles,
            len(detections),
            (time.perf_counter() - started) * 1000,
        )
        return detections

    def _use_tiling(self, width: int, height: int) -> bool:
        mode = self._settings.text_tiling
        if mode == "off":
            return False
        if mode == "on":
            return True
        return max(width, height) >= self._settings.text_tiling_min_side

    def _infer(self, image: Frame) -> tuple[FloatArray, FloatArray]:
        """Jeden przebieg. Ramki ``x1, y1, x2, y2`` w pikselach ``image``."""
        import cv2

        height, width = image.shape[:2]
        scale = min(1.0, self._settings.text_det_side / max(height, width))
        new_h = max(_DB_STRIDE, round(height * scale / _DB_STRIDE) * _DB_STRIDE)
        new_w = max(_DB_STRIDE, round(width * scale / _DB_STRIDE) * _DB_STRIDE)
        resized = cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)
        rgb = resized[:, :, ::-1].astype(np.float32) / 255.0
        blob = ((rgb - _DB_MEAN) / _DB_STD).transpose(2, 0, 1)[None].astype(np.float32)
        session = self._session.get()
        prob = np.asarray(
            session.run(None, {session.get_inputs()[0].name: blob})[0], dtype=np.float32
        ).reshape(new_h, new_w)
        boxes, scores = db_postprocess(
            prob,
            self._settings.text_thresh,
            self._settings.text_box_thresh,
            self._settings.text_unclip_ratio,
            self._settings.text_min_box_px,
        )
        if len(boxes):
            boxes = boxes * np.array(
                [width / new_w, height / new_h, width / new_w, height / new_h], np.float32
            )
        return boxes, scores


# --- fabryka ------------------------------------------------------------------------


def text_weights_ready() -> bool:
    """Prawda, gdy model tekstu istnieje i sesja ORT daje się utworzyć (nie jest atrapą)."""
    resolved = os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    profile = load_profile(resolved)
    settings = load_vision_settings(resolved)
    detector = DbTextDetector(settings, profile, resolved)
    if detector.is_stub:
        return False
    try:
        detector._session.get()
    except Exception:
        logger.warning("Nie udało się załadować modelu tekstu: traktuję detektor jako atrapę.")
        return False
    return True


def plates_weights_ready() -> bool:
    """Prawda, gdy plik wag tablic istnieje (``PlateDetector`` nie jest atrapą)."""
    resolved = os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    profile = load_profile(resolved)
    settings = load_vision_settings(resolved)
    return not PlateDetector(settings, profile, resolved).is_stub


def build_detectors(
    profile_name: str | None = None, settings: VisionSettings | None = None
) -> dict[str, Detector]:
    """Tworzy detektory ``face``, ``plate``, ``text`` wg profilu (``APP_PROFILE``), leniwie."""
    resolved = profile_name or os.environ.get(ENV_PROFILE, DEFAULT_PROFILE)
    profile = load_profile(resolved)
    vision = settings if settings is not None else load_vision_settings(resolved)
    return {
        "face": YuNetFaceDetector(vision, profile, resolved),
        "plate": PlateDetector(vision, profile, resolved),
        "text": DbTextDetector(vision, profile, resolved),
    }
