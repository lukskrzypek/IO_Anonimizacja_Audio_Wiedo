"""Nagłówki bezpieczeństwa dla wszystkich odpowiedzi i maskowanie tokenów podglądu w logach."""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "media-src 'self' blob:; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
STATIC_PREFIX = "/static/"
_PREVIEW_PATH_RE = re.compile(r"/preview/[^\s?\"']+")
PREVIEW_MASK = "/preview/***"


def mask_preview_path(text: str) -> str:
    return _PREVIEW_PATH_RE.sub(PREVIEW_MASK, text)


class PreviewPathMaskFilter(logging.Filter):
    """Zamienia ``/preview/<token>`` na ``/preview/***`` w rekordach logu dostępowego."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = mask_preview_path(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(
                mask_preview_path(a) if isinstance(a, str) else a for a in record.args
            )
        return True


def install_log_masking() -> None:
    """Filtr na logu dostępowym uvicorna (idempotentny)."""
    logger = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, PreviewPathMaskFilter) for f in logger.filters):
        logger.addFilter(PreviewPathMaskFilter())


def _cacheable(path: str) -> bool:
    """Tylko strona GUI i jej zasoby mogą być w pamięci podręcznej; API (w tym /auth) nie."""
    return path == "/" or path.startswith(STATIC_PREFIX)


def add_security_headers(app: FastAPI) -> None:
    install_log_masking()

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if not _cacheable(request.url.path):
            response.headers["Cache-Control"] = "no-store"
        return response
