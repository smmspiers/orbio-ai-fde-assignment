"""The composition root: the whole app wired as in production, with PydanticAI's test model."""

import logging
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sazon.bootstrap import Speech, build
from sazon.main import create_app
from sazon.platform.settings import ROOT, Settings, export_provider_keys
from support.database import migrate


def settings(tmp_path: Path, *, llm_model: str = "anthropic:claude-haiku-5-5") -> Settings:
    return Settings(
        database_url=migrate(tmp_path),
        dbos_system_database_url=f"sqlite:///{tmp_path / 'dbos.sqlite'}",
        llm_model=llm_model,
    )


async def test_without_an_llm_the_app_starts_without_the_chat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with caplog.at_level(logging.WARNING, logger="sazon.bootstrap"):
        container = build(settings(tmp_path))
    await container.engine.dispose()
    assert container.screening is None
    assert container.recruitment is not None
    assert container.screening_stats is not None
    assert "ANTHROPIC_API_KEY" in caplog.text


@pytest.fixture
def app(tmp_path: Path) -> Iterator[TestClient]:
    with TestClient(create_app(settings(tmp_path, llm_model="test"))) as client:
        yield client


def test_with_an_llm_the_whole_chat_is_wired(app: TestClient) -> None:
    started = app.post("/api/screenings", json={})
    assert started.status_code == 201
    screening_id = started.json()["screeningId"]
    assert "privacidad" in started.json()["reply"]  # the fixed greeting, with its consent link

    turn = app.post(f"/api/screenings/{screening_id}/messages", json={"text": "Sí, acepto"})
    assert turn.status_code == 200, turn.text
    assert turn.json()["reply"]

    erased = app.delete(f"/api/screenings/{screening_id}/personal-data")
    assert erased.status_code == 204
    stats = app.get("/api/analytics/screenings").json()
    assert (stats["started"], stats["outcomes"]["opted_out"]) == (1, 1)


def test_provider_keys_come_from_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "SAZON_LLM_MODEL=x\nANTHROPIC_API_KEY=from-file\nOPENAI_API_KEY=from-file\n"
    )
    monkeypatch.setattr(Settings, "model_config", Settings.model_config | {"env_file": env_file})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")  # so the test's changes are undone afterwards
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setenv("OPENAI_API_KEY", "from-environment")

    export_provider_keys(Settings())

    assert os.environ["ANTHROPIC_API_KEY"] == "from-file"
    assert os.environ["OPENAI_API_KEY"] == "from-environment"  # the environment wins
    assert "SAZON_LLM_MODEL" not in os.environ


def test_relative_sqlite_paths_mean_the_repository_root() -> None:
    settings = Settings(
        database_url="sqlite:///./sazon.sqlite", dbos_system_database_url="sqlite://"
    )
    assert settings.database_url == f"sqlite:///{ROOT / 'sazon.sqlite'}"
    assert settings.dbos_system_database_url == "sqlite://"  # anything else is left alone


def test_voice_is_off_when_turned_off() -> None:
    assert Speech.load(Settings(voice=False)) == Speech()


def test_missing_speech_models_leave_voice_off_and_say_why(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="sazon.bootstrap"):
        speech = Speech.load(Settings(voice=True, speech_models_dir=tmp_path))
    assert speech == Speech()
    assert "pnpm models:fetch" in caplog.text
