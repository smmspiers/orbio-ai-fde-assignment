from fastapi.testclient import TestClient

from sazon.main import create_app
from sazon.platform.settings import Settings


def test_health() -> None:
    app = create_app(Settings(database_url="sqlite://"))
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
