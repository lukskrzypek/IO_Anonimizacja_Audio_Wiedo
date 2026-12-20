"""Markery wspólne. Security i API liczą scrypt przy każdym teście (`configure` / hasło)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from core import registry

_SCRYPT_PACKAGES = frozenset({"security", "api"})


def _reset_registry() -> None:
    # Podmiana procesorów zeruje również maskery i obsługę oryginałów.
    registry.register_audio(registry.stub_process_audio)
    registry.register_video(registry.stub_process_video)
    registry.set_plates_active(lambda: False)
    registry.set_text_active(lambda: False)


@pytest.fixture(autouse=True)
def _isolate_registry() -> Iterator[None]:
    _reset_registry()
    yield
    _reset_registry()


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        parts = Path(str(item.path)).parts
        if "tests" not in parts:
            continue
        index = parts.index("tests")
        if index + 1 < len(parts) and parts[index + 1] in _SCRYPT_PACKAGES:
            item.add_marker(pytest.mark.slow)
