"""The composition root: the whole app wired as in production, with PydanticAI's test model."""

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sazon.bootstrap import build
from sazon.main import create_app
from sazon.platform.settings import Settings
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
