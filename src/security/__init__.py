"""Moduł security: szyfrowanie, magazyn mapowań, użytkownicy z 2FA, log audytowy."""

from .audit import audit, read_audit, verify_audit_chain
from .backup import export_backup, import_backup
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
from .rotation import rotate_master_key
from .store import delete_mappings, load_mapping, save_mapping
from .users import (
    Session,
    authenticate,
    authorize_restore,
    create_user,
    get_session,
    logout,
)

__all__ = [
    "AuthenticationError", "AuthorizationError", "ConfigError", "DecryptionError",
    "NotFoundError", "SecurityError", "Session", "UserExistsError",
    "audit", "authenticate", "authorize_restore", "configure", "create_user", "decrypt_blob",
    "delete_mappings",
    "derive_key", "encrypt_blob", "export_backup", "get_session", "import_backup",
    "load_mapping", "logout", "read_audit",
    "reset", "rotate_master_key", "save_mapping", "verify_audit_chain",
]  # fmt: skip
