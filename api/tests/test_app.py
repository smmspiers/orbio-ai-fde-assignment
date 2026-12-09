from pathlib import Path

from fastapi.testclient import TestClient

from sazon.main import create_app
from sazon.platform.settings import Settings


def test_app_starts_with_durable_execution_and_reports_health(tmp_path: Path) -> None:
    settings = Settings(
        database_url="sqlite://",
        dbos_system_database_url=f"sqlite:///{tmp_path / 'dbos.sqlite'}",
    )
    with TestClient(create_app(settings)) as client:  # runs the lifespan: DBOS launch + shutdown
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert (tmp_path / "dbos.sqlite").exists()
