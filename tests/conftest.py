"""Markery wspólne. Security i API liczą scrypt przy każdym teście (`configure` / hasło)."""

from __future__ import annotations

from pathlib import Path

import pytest

_SCRYPT_PACKAGES = frozenset({"security", "api"})


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        parts = Path(str(item.path)).parts
        if "tests" not in parts:
            continue
        index = parts.index("tests")
        if index + 1 < len(parts) and parts[index + 1] in _SCRYPT_PACKAGES:
            item.add_marker(pytest.mark.slow)
