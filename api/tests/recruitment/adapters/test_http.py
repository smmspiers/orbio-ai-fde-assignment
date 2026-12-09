"""The recruiter API over the real wiring (``bootstrap.recruitment_on``) and SQLite."""

from collections.abc import AsyncIterator, Iterator
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from sazon.bootstrap import recruitment_on
from sazon.main import create_app
from sazon.platform.db import Sessions, make_sessions
from sazon.platform.settings import Settings
from sazon.recruitment.adapters.inbound.http import router
from sazon.recruitment.adapters.outbound.persistence.repository import SqlCandidateRepository
from sazon.recruitment.application.use_cases.create_candidate import CreateCandidate
from sazon.shared_kernel.ids import CandidateId
from support.database import migrated_engine
from support.fakes import FixedClock
from support.recruitment_fakes import QUALIFIED_AT, new_candidate_request

NOW = QUALIFIED_AT + timedelta(days=1)
MARTA = {"X-Recruiter": "Marta Ruiz"}


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    engine = migrated_engine(tmp_path)
    yield engine
    await engine.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> Sessions:
    return make_sessions(engine)


@pytest.fixture
def client(sessions: Sessions, engine: AsyncEngine) -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.state.recruitment = recruitment_on(sessions, FixedClock(NOW))
    with TestClient(app) as client:
        yield client


@pytest.fixture
async def candidate_id(sessions: Sessions, engine: AsyncEngine) -> str:
    request = new_candidate_request(CandidateId(uuid4()))
    await CreateCandidate(candidates=SqlCandidateRepository(sessions)).execute(request)
    return str(request.candidate_id)


def detail(client: TestClient, candidate_id: str) -> dict:
    response = client.get(f"/api/recruiter/candidates/{candidate_id}")
    assert response.status_code == 200
    return response.json()


# ── reads ────────────────────────────────────────────────────────────────────────────────────


def test_the_queue(client: TestClient, candidate_id: str) -> None:
    response = client.get("/api/recruiter/candidates")
    assert response.status_code == 200
    page = response.json()
    assert page["total"] == 1
    (item,) = page["items"]
    assert item["candidateId"] == candidate_id
    assert item["fullName"] == "Ana García"
    assert item["needsReview"] == ["start_date"]
    assert item["qualifiedAt"].endswith("Z") or item["qualifiedAt"].endswith("+00:00")


@pytest.mark.usefixtures("candidate_id")
@pytest.mark.parametrize(
    ("query", "total"),
    [
        ("status=new", 1),
        ("status=hired&status=rejected", 0),
        ("city=madrid", 1),
        ("search=xyz", 0),
        ("needsReview=true", 1),
        ("qualifiedFrom=2030-01-01", 0),
        ("sort=experience&limit=1&offset=0", 1),
    ],
)
def test_filters_are_camel_case_query_parameters(
    client: TestClient, query: str, total: int
) -> None:
    response = client.get(f"/api/recruiter/candidates?{query}")
    assert response.status_code == 200, response.text
    assert response.json()["total"] == total


@pytest.mark.parametrize(
    "query", ["limit=0", "limit=101", "offset=-1", "status=maybe", "colour=red"]
)
def test_bad_list_parameters(client: TestClient, query: str) -> None:
    assert client.get(f"/api/recruiter/candidates?{query}").status_code == 422


def test_a_candidate(client: TestClient, candidate_id: str) -> None:
    body = detail(client, candidate_id)
    assert body["candidate"]["status"] == "new"
    assert body["rawQuotes"] == {"full_name": "soy Ana García"}
    assert body["history"][0]["by"] is None
    assert body["transcript"] == []
    assert body["erased"] is False


def test_an_unknown_candidate(client: TestClient) -> None:
    assert client.get(f"/api/recruiter/candidates/{uuid4()}").status_code == 404


def test_the_overview(client: TestClient, candidate_id: str) -> None:
    client.post(f"/api/recruiter/candidates/{candidate_id}/shortlist", headers=MARTA)
    overview = client.get("/api/recruiter/overview").json()
    assert overview["statusCounts"] == {
        "new": 0,
        "shortlisted": 1,
        "interview": 0,
        "hired": 0,
        "rejected": 0,
    }
    assert overview["cities"] == ["Madrid"]


# ── decisions ────────────────────────────────────────────────────────────────────────────────


def test_a_recruiter_takes_a_candidate_to_hired(client: TestClient, candidate_id: str) -> None:
    base = f"/api/recruiter/candidates/{candidate_id}"
    interview = (NOW + timedelta(days=2)).isoformat()
    for path, body in [
        ("/shortlist", None),
        ("/interview", {"at": interview}),
        ("/notes", {"text": "Muy puntual"}),
        ("/hire", None),
    ]:
        response = client.post(base + path, json=body, headers=MARTA)
        assert response.status_code == 204, (path, response.text)

    body = detail(client, candidate_id)
    assert body["candidate"]["status"] == "hired"
    assert [h["status"] for h in body["history"]] == ["new", "shortlisted", "interview", "hired"]
    assert body["history"][-1]["by"] == "Marta Ruiz"
    assert body["notes"] == [
        {"author": "Marta Ruiz", "text": "Muy puntual", "writtenAt": body["notes"][0]["writtenAt"]}
    ]


def test_rejecting_keeps_the_reason(client: TestClient, candidate_id: str) -> None:
    response = client.post(
        f"/api/recruiter/candidates/{candidate_id}/reject",
        json={"reason": "Ya encontró trabajo"},
        headers=MARTA,
    )
    assert response.status_code == 204
    assert detail(client, candidate_id)["history"][-1]["reason"] == "Ya encontró trabajo"


@pytest.mark.parametrize(
    ("path", "body", "code"),
    [
        ("/hire", None, 409),  # new → hired skips the pipeline
        ("/reject", {"reason": "   "}, 422),  # blank once trimmed: the domain says no
        ("/reject", {}, 422),
        ("/notes", {"text": ""}, 422),
        ("/interview", {"at": "2026-12-12T10:00:00"}, 422),  # no time zone
    ],
)
def test_decisions_the_rules_refuse(
    client: TestClient, candidate_id: str, path: str, body: dict | None, code: int
) -> None:
    response = client.post(
        f"/api/recruiter/candidates/{candidate_id}{path}", json=body, headers=MARTA
    )
    assert response.status_code == code, response.text
    assert detail(client, candidate_id)["candidate"]["status"] == "new"


def test_a_decision_on_an_unknown_candidate(client: TestClient) -> None:
    response = client.post(f"/api/recruiter/candidates/{uuid4()}/shortlist", headers=MARTA)
    assert response.status_code == 404


@pytest.mark.parametrize("headers", [{}, {"X-Recruiter": "   "}])
def test_decisions_need_a_recruiter(
    client: TestClient, candidate_id: str, headers: dict[str, str]
) -> None:
    response = client.post(f"/api/recruiter/candidates/{candidate_id}/shortlist", headers=headers)
    assert response.status_code == 422


# ── wiring ───────────────────────────────────────────────────────────────────────────────────


def test_unwired_routes_answer_503() -> None:
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        assert client.get("/recruiter/overview").status_code == 503


async def test_the_app_mounts_and_wires_the_recruiter_api(tmp_path: Path) -> None:
    engine = migrated_engine(tmp_path)
    await engine.dispose()
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'sazon.sqlite'}",
        dbos_system_database_url=f"sqlite:///{tmp_path / 'dbos.sqlite'}",
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/recruiter/overview").status_code == 200
        paths = client.get("/openapi.json").json()["paths"]
    assert "/api/recruiter/candidates/{candidate_id}/reject" in paths
