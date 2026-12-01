"""Wyjątki wspólne dla rdzenia aplikacji."""


class ValidationError(Exception):
    """Błąd danych wejściowych z kodem i komunikatem po polsku (CONTRACTS.md sekcja 8)."""

    def __init__(self, code: str, message_pl: str) -> None:
        self.code = code
        self.message_pl = message_pl
        super().__init__(f"{code}: {message_pl}")


class MediaError(Exception):
    """Błąd FFmpeg przy rozdzielaniu albo składaniu ścieżek. Komunikat po polsku."""

    def __init__(self, code: str, message_pl: str) -> None:
        self.code = code
        self.message_pl = message_pl
        super().__init__(f"{code}: {message_pl}")
