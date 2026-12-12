"""Nagłówki bezpieczeństwa dla wszystkich odpowiedzi."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
STATIC_PREFIX = "/static/"


def _cacheable(path: str) -> bool:
    """Tylko strona GUI i jej zasoby mogą być w pamięci podręcznej; API (w tym /auth) nie."""
    return path == "/" or path.startswith(STATIC_PREFIX)


def add_security_headers(app: FastAPI) -> None:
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
