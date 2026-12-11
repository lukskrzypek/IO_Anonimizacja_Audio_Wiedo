"""Wyjątki modułu security. Komunikaty celowo ogólne (bez danych wrażliwych).

Każdy wyjątek ma maszynowy `code` (stabilny, dla GUI/API); komunikat jest po polsku.
"""


class SecurityError(Exception):
    """Bazowy wyjątek modułu."""

    default_code = "security_error"

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code or self.default_code


class ConfigError(SecurityError):
    """Brak lub błędna konfiguracja (katalog danych, hasło główne)."""

    default_code = "config_error"


class DecryptionError(SecurityError):
    """Deszyfrowanie nie powiodło się: zły klucz, zły AAD lub zmanipulowane dane."""

    default_code = "decryption_error"


class AuthenticationError(SecurityError):
    """Logowanie nieudane. Przy logowaniu zawsze ten sam komunikat i kod, niezależnie od przyczyny.

    Przy `authorize_restore` (użytkownik jest już zalogowany) kod może być bardziej szczegółowy,
    np. `totp_wait_next_code` (kod z tego samego kroku 30 s był już użyty).
    """

    default_code = "invalid_credentials"


class AuthorizationError(SecurityError):
    """Brak uprawnień (rola) lub nieprawidłowa/wygasła sesja."""

    default_code = "not_authorized"


class NotFoundError(SecurityError):
    """Nie znaleziono mapowania."""

    default_code = "not_found"


class UserExistsError(SecurityError):
    """Użytkownik o takim loginie już istnieje."""

    default_code = "user_exists"
