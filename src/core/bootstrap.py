"""Rejestracja prawdziwych modułów przy starcie pipeline i (w P5) przy starcie API.

``register_all`` jest idempotentne: drugi raz w tym samym procesie nie importuje modułów
ponownie. Brak zależności (na przykład ``cv2`` albo ``faster_whisper``) zostawia atrapę
i zapisuje ostrzeżenie, bez wyjątku dla wywołującego.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from core import registry

logger = logging.getLogger(__name__)

_done = False


def register_all() -> dict[str, bool]:
    """Podpina ``vision`` i ``audio``. Zwraca, czy moduł jest prawdziwy (nie atrapa).

    Klucze: ``video``, ``audio``. Tablice i tekst są osobno w logu (``plates=``,
    ``text=`` ``active|stub``), bo należą do zakresów ``face`` i ``txt``, a nie do osobnych modułów.
    """
    global _done
    if not _done:
        _try("video", _register_video)
        _try("audio", _register_audio)
        _done = True
    video_real = not registry.is_video_stub()
    audio_real = not registry.is_audio_stub()
    plates = "active" if registry.plates_active() else "stub"
    text = "active" if registry.text_active() else "stub"
    logger.info(
        "modules video=%s audio=%s plates=%s text=%s",
        "real" if video_real else "stub",
        "real" if audio_real else "stub",
        plates,
        text,
    )
    return {"video": video_real, "audio": audio_real}


def _try(name: str, register: Callable[[], None]) -> None:
    try:
        register()
    except Exception as exc:
        logger.warning("module %s stayed stub: %s", name, type(exc).__name__)


def _register_video() -> None:
    from vision.video import register

    register()


def _register_audio() -> None:
    from audio.pipeline import register

    register()
