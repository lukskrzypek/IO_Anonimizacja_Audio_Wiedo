import pytest

import security
from security import config


@pytest.fixture(autouse=True)
def sec(tmp_path):
    security.configure(tmp_path / "data", "haslo-glowne-testowe")
    yield tmp_path / "data"
    security.reset()


@pytest.fixture
def clock(monkeypatch):
    """Sterowalny zegar modułu."""
    state = {"t": 1_800_000_000.0}
    monkeypatch.setattr(config, "now", lambda: state["t"])
    return state
