"""Jednolity kształt błędów API: ``{"code": ..., "message_pl": ...}`` na najwyższym poziomie.

CONTRACTS v0.3 pkt d. Komunikaty są po polsku, bez ścieżek, bez treści wyjątków i bez
szczegółów serwera. Żaden handler nie przepisuje tekstu z wyjątku (poza własnym ``detail``
w kształcie ``{"code", "message_pl"}``, który tworzy ``api_error``).
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

import security
from core.errors import ValidationError as CoreValidationError

logger = logging.getLogger(__name__)

_DEFAULTS: dict[int, tuple[str, str]] = {
    400: ("bad_request", "Nieprawidłowe żądanie."),
    401: ("unauthorized", "Wymagane zalogowanie."),
    403: ("forbidden", "Brak uprawnień."),
    404: ("not_found", "Nie znaleziono zasobu."),
    405: ("method_not_allowed", "Ta metoda nie jest dozwolona dla tego adresu."),
    413: ("payload_too_large", "Przesłane dane są zbyt duże."),
    422: ("validation_error", "Błąd walidacji danych wejściowych."),
    429: ("too_many_requests", "Zbyt wiele żądań. Spróbuj ponownie później."),
    501: ("not_implemented", "Ta funkcja nie jest jeszcze dostępna."),
    503: ("service_unavailable", "Usługa jest chwilowo niedostępna."),
}
_FALLBACK = ("error", "Nie udało się obsłużyć żądania.")
INTERNAL = ("internal_error", "Wystąpił błąd serwera. Spróbuj ponownie później.")


_MESSAGES_BY_FIELD = {
    "retention_days": "Retencja musi mieścić się w przedziale 5–30 dni.",
    "scope": "Wybierz co najmniej jeden zakres anonimizacji (Twarz, Tekst lub Audio).",
    "voice_mode": "Tryb głosu musi być mute albo modify.",
    "language": "Język musi być pl albo en.",
    "format": "Format raportu musi być json albo csv.",
    "limit": "Limit zadań musi być liczbą całkowitą od 1 do 100.",
    "bbox": "Ramka musi mieć cztery liczby od 0 do 1, a szerokość i wysokość muszą być dodatnie.",
    "label": "Etykieta musi być jedną z: name, phone, email, pesel, address, plate.",
    "status": "Status musi być jednym z: auto, approved, rejected, manual.",
    "type": "Typ detekcji musi być jednym z: face, plate, text, speech_pii, voice.",
    "start_ms": "Czas początku musi być nieujemną liczbą milisekund.",
    "end_ms": "Czas końca musi być nieujemną liczbą milisekund.",
}
_MESSAGES_BY_MARKER = {
    "bbox_invalid": _MESSAGES_BY_FIELD["bbox"],
    "label_invalid": _MESSAGES_BY_FIELD["label"],
    "time_order": "Czas początku nie może być późniejszy niż czas końca.",
}


def error_body(code: str, message_pl: str) -> dict[str, str]:
    return {"code": code, "message_pl": message_pl}


def api_error(
    status: int, code: str, message_pl: str, headers: dict[str, str] | None = None
) -> HTTPException:
    """Wyjątek, który ``http_exception_handler`` zamieni na ``{"code", "message_pl"}``."""
    return HTTPException(status_code=status, detail=error_body(code, message_pl), headers=headers)


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)
    detail: Any = exc.detail
    if (
        isinstance(detail, dict)
        and isinstance(detail.get("code"), str)
        and isinstance(detail.get("message_pl"), str)
    ):
        body = error_body(detail["code"], detail["message_pl"])
    else:  # detail tekstowy (np. routing) może mieć angielski tekst: używamy własnego
        body = error_body(*_DEFAULTS.get(exc.status_code, _FALLBACK))
    return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)


async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    msg = _DEFAULTS[422][1]
    for err in exc.errors():  # tylko do wyboru komunikatu; nic z wejścia nie trafia do odpowiedzi
        if err.get("loc") == ("query", "status"):
            msg = "Dozwolone statusy zadań: queued, running, review, published, rejected, error."
            continue
        loc = ".".join(str(x) for x in err.get("loc", ()))
        text = str(err.get("msg", ""))
        for marker, message in _MESSAGES_BY_MARKER.items():
            if marker in text:
                msg = message
        for part, message in _MESSAGES_BY_FIELD.items():
            if part in loc.split("."):
                msg = message
    return JSONResponse(status_code=422, content=error_body("validation_error", msg))


async def core_validation_handler(request: Request, exc: Exception) -> JSONResponse:
    """``core.errors.ValidationError`` → 422 z ``code`` i ``message_pl`` z wyjątku."""
    assert isinstance(exc, CoreValidationError)
    return JSONResponse(status_code=422, content=error_body(exc.code, exc.message_pl))


async def security_config_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("security unavailable: %s", type(exc).__name__)
    return JSONResponse(
        status_code=503,
        content=error_body("security_unavailable", "Moduł bezpieczeństwa nie jest skonfigurowany."),
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("unhandled error: %s", type(exc).__name__)  # bez treści wyjątku i ścieżek
    return JSONResponse(status_code=500, content=error_body(*INTERNAL))


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(CoreValidationError, core_validation_handler)
    app.add_exception_handler(security.ConfigError, security_config_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
