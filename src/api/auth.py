"""Sesja Bearer: zależność ``require_session`` oparta o ``security.get_session``."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

import security

from .errors import api_error

_WWW_AUTH = {"WWW-Authenticate": "Bearer"}


def bearer_token(request: Request) -> str | None:
    """Token z nagłówka ``Authorization: Bearer <token>`` albo None."""
    header = request.headers.get("authorization")
    if not header:
        return None
    scheme, _, token = header.partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        return None
    return token


def require_session(request: Request) -> security.Session:
    """401 ``{"code", "message_pl"}`` bez tokenu, ze złym, wygasłym lub unieważnionym tokenem.

    Rola pochodzi z bazy ``security`` (nie z tokenu ani z nagłówków żądania).
    """
    token = bearer_token(request)
    if token is None:
        raise api_error(401, "unauthorized", "Wymagane zalogowanie.", _WWW_AUTH)
    try:
        return security.get_session(token)
    except security.AuthorizationError:
        raise api_error(
            401,
            "session_invalid",
            "Sesja wygasła lub jest nieprawidłowa. Zaloguj się ponownie.",
            _WWW_AUTH,
        ) from None


CurrentSession = Annotated[security.Session, Depends(require_session)]
