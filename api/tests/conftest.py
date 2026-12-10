"""Tests never read the developer's ``.env``: no real API keys, no local overrides."""

import pytest

from sazon.platform.settings import Settings


@pytest.fixture(autouse=True)
def _no_env_file(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Settings, "model_config", Settings.model_config | {"env_file": None})
    # The speech models are optional and large: only tests/speech loads them, when installed.
    monkeypatch.setenv("SAZON_VOICE", "false")
