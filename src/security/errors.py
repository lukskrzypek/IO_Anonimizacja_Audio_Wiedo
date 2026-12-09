"""Wyjątki modułu security. Komunikaty celowo ogólne (bez danych wrażliwych)."""


class SecurityError(Exception):
    """Bazowy wyjątek modułu."""


class ConfigError(SecurityError):
    """Brak lub błędna konfiguracja (katalog danych, hasło główne)."""


class DecryptionError(SecurityError):
    """Deszyfrowanie nie powiodło się: zły klucz, zły AAD lub zmanipulowane dane."""


class AuthenticationError(SecurityError):
    """Logowanie nieudane. Zawsze ten sam komunikat, niezależnie od przyczyny."""


class AuthorizationError(SecurityError):
    """Brak uprawnień (rola) lub nieprawidłowa/wygasła sesja."""


class NotFoundError(SecurityError):
    """Nie znaleziono mapowania."""


class UserExistsError(SecurityError):
    """Użytkownik o takim loginie już istnieje."""
