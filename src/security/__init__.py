"""Moduł security: szyfrowanie, magazyn mapowań, użytkownicy z 2FA, log audytowy."""

from .audit import audit, read_audit, verify_audit_chain
from .config import configure, reset
from .crypto import decrypt_blob, derive_key, encrypt_blob
from .errors import (
    AuthenticationError,
    AuthorizationError,
    ConfigError,
    DecryptionError,
    NotFoundError,
    SecurityError,
    UserExistsError,
)
from .store import load_mapping, recover_original, save_mapping
from .users import Session, authenticate, create_user

__all__ = [
    "AuthenticationError", "AuthorizationError", "ConfigError", "DecryptionError",
    "NotFoundError", "SecurityError", "Session", "UserExistsError",
    "audit", "authenticate", "configure", "create_user", "decrypt_blob", "derive_key",
    "encrypt_blob", "load_mapping", "read_audit", "recover_original", "reset",
    "save_mapping", "verify_audit_chain",
]  # fmt: skip
