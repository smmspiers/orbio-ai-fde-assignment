"""The query services over the SQL read models, against SQLite built by the migrations."""

from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from sazon.platform.db import Sessions, make_sessions
from sazon.recruitment.adapters.outbound.persistence.repository import SqlCandidateRepository
from sazon.recruitment.adapters.outbound.read_model.candidate_detail import (
    SqlCandidateDetailReadModel,
)
from sazon.recruitment.adapters.outbound.read_model.candidate_list import SqlCandidateListReadModel
from sazon.recruitment.adapters.outbound.read_model.pipeline_overview import (
    SqlPipelineOverviewReadModel,
)
from sazon.recruitment.application.errors import CandidateNotFound
from sazon.recruitment.application.queries.get_candidate_detail import GetCandidateDetail
from sazon.recruitment.application.queries.get_pipeline_overview import GetPipelineOverview
from sazon.recruitment.application.queries.list_candidates import ListCandidates
from sazon.recruitment.application.queries.views import (
    CandidateFilter,
    CandidatePage,
    CandidateSort,
    PageRequest,
)
from sazon.recruitment.application.use_cases.create_candidate import CreateCandidate
from sazon.recruitment.domain.status import PipelineStatus
from sazon.screening.adapters.outbound.persistence.repository import SqlScreeningRepository
from sazon.shared_kernel.ids import CandidateId
from sazon.shared_kernel.language import Language
from support.database import migrated_engine
from support.recruitment_fakes import QUALIFIED_AT, new_candidate_request
from support.screening_builders import NOW, fully_answered

DAY = timedelta(days=1)


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    engine = migrated_engine(tmp_path)
    yield engine
    await engine.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> Sessions:
    return make_sessions(engine)


@pytest.fixture
def candidates(sessions: Sessions, engine: AsyncEngine) -> SqlCandidateRepository:
    return SqlCandidateRepository(sessions)


@pytest.fixture
def list_candidates(sessions: Sessions, engine: AsyncEngine) -> ListCandidates:
    return ListCandidates(candidates=SqlCandidateListReadModel(sessions))


@pytest.fixture
def get_detail(sessions: Sessions, engine: AsyncEngine) -> GetCandidateDetail:
    return GetCandidateDetail(details=SqlCandidateDetailReadModel(sessions))


@pytest.fixture
def get_overview(sessions: Sessions, engine: AsyncEngine) -> GetPipelineOverview:
    return GetPipelineOverview(overview=SqlPipelineOverviewReadModel(sessions))


async def add(candidates: SqlCandidateRepository, **changes: Any) -> CandidateId:
    request = replace(new_candidate_request(CandidateId(uuid4())), **changes)
    await CreateCandidate(candidates=candidates).execute(request)
    return request.candidate_id


async def change(
    candidates: SqlCandidateRepository, candidate_id: CandidateId, action: str
) -> None:
    candidate = await candidates.get(candidate_id)
    match action:
        case "shortlist":
            candidate.shortlist(by="marta", now=NOW)
        case "reject":
            candidate.reject("no contesta", by="marta", now=NOW)
        case "erase":
            candidate.erase_personal_data(now=NOW)
    await candidates.save(candidate)


def names(page: CandidatePage) -> list[str]:
    return [item.full_name for item in page.items]


@pytest.fixture
async def team(candidates: SqlCandidateRepository) -> dict[str, CandidateId]:
    """Four candidates across two cities, statuses and qualification days."""
    ids = {
        "ana": await add(
            candidates, full_name="Ana García", qualified_at=QUALIFIED_AT, years_experience=2
        ),
        "luis": await add(
            candidates,
            full_name="Luis Pérez",
            qualified_at=QUALIFIED_AT + DAY,
            years_experience=5,
            start_date=date(2026, 12, 11),
            low_confidence=(),
        ),
        "maria": await add(
            candidates,
            full_name="María López",
            city="Ciudad de México",
            country="MX",
            qualified_at=QUALIFIED_AT + 2 * DAY,
            years_experience=0,
            low_confidence=(),
        ),
        "erased": await add(
            candidates, full_name="Borrado Total", qualified_at=QUALIFIED_AT + 3 * DAY
        ),
    }
    await change(candidates, ids["luis"], "shortlist")
    await change(candidates, ids["maria"], "reject")
    await change(candidates, ids["erased"], "erase")
    return ids


# ── list ─────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.usefixtures("team")
async def test_the_default_queue_is_newest_first_without_erased_candidates(
    list_candidates: ListCandidates,
) -> None:
    page = await list_candidates.execute()
    assert names(page) == ["María López", "Luis Pérez", "Ana García"]
    assert page.total == 3
    assert page.items[0].qualified_at.tzinfo is not None


@pytest.mark.usefixtures("team")
@pytest.mark.parametrize(
    ("filter", "expected"),
    [
        (CandidateFilter(statuses=frozenset({PipelineStatus.NEW})), ["Ana García"]),
        (
            CandidateFilter(statuses=frozenset({PipelineStatus.NEW, PipelineStatus.SHORTLISTED})),
            ["Luis Pérez", "Ana García"],
        ),
        (CandidateFilter(city="ciudad de méxico"), ["María López"]),
        (CandidateFilter(search="garc"), ["Ana García"]),
        (CandidateFilter(search="%"), []),
        (CandidateFilter(needs_review=True), ["Ana García"]),
        (
            CandidateFilter(
                qualified_from=(QUALIFIED_AT + DAY).date(),
                qualified_to=(QUALIFIED_AT + DAY).date(),
            ),
            ["Luis Pérez"],
        ),
    ],
    ids=["status", "statuses", "city", "search", "wildcard is literal", "review", "dates"],
)
async def test_filters(
    list_candidates: ListCandidates, filter: CandidateFilter, expected: list[str]
) -> None:
    assert names(await list_candidates.execute(filter)) == expected


@pytest.mark.usefixtures("team")
@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        (CandidateSort.START_DATE, ["Luis Pérez", "Ana García", "María López"]),
        (CandidateSort.EXPERIENCE, ["Luis Pérez", "Ana García", "María López"]),
    ],
)
async def test_sorting(
    list_candidates: ListCandidates, sort: CandidateSort, expected: list[str]
) -> None:
    assert names(await list_candidates.execute(page=PageRequest(sort=sort))) == expected


@pytest.mark.usefixtures("team")
async def test_paging(list_candidates: ListCandidates) -> None:
    first = await list_candidates.execute(page=PageRequest(limit=2))
    second = await list_candidates.execute(page=PageRequest(limit=2, offset=2))
    assert names(first) == ["María López", "Luis Pérez"]
    assert names(second) == ["Ana García"]
    assert first.total == second.total == 3


def test_page_requests_are_bounded() -> None:
    with pytest.raises(ValueError, match="limit"):
        PageRequest(limit=0)
    with pytest.raises(ValueError, match="limit"):
        PageRequest(limit=1000)


@pytest.mark.usefixtures("team")
async def test_the_pipeline_overview(get_overview: GetPipelineOverview) -> None:
    overview = await get_overview.execute()
    assert overview.status_counts == {
        PipelineStatus.NEW: 1,
        PipelineStatus.SHORTLISTED: 1,
        PipelineStatus.INTERVIEW: 0,
        PipelineStatus.HIRED: 0,
        PipelineStatus.REJECTED: 1,
    }
    assert overview.cities == ["Ciudad de México", "Madrid"]


# ── detail ───────────────────────────────────────────────────────────────────────────────────


async def test_the_detail_shows_answers_history_notes_and_the_screening_transcript(
    sessions: Sessions,
    engine: AsyncEngine,
    candidates: SqlCandidateRepository,
    get_detail: GetCandidateDetail,
) -> None:
    screening = fully_answered()
    screening.receive("sí, todo correcto", now=NOW)
    screening.confirm_recap(now=NOW)
    screening.reply("¡Gracias! Un reclutador te contactará.", now=NOW)
    await SqlScreeningRepository(sessions).add(screening)
    candidate_id = await add(candidates, candidate_id=CandidateId(screening.id))
    candidate = await candidates.get(candidate_id)
    candidate.add_note("Llamar por la tarde", author="marta", now=NOW)
    await candidates.save(candidate)

    detail = await get_detail.execute(candidate_id)

    assert detail.candidate.full_name == "Ana García"
    assert detail.raw_quotes == {"full_name": "soy Ana García"}
    assert [h.status for h in detail.history] == [PipelineStatus.NEW]
    assert [n.text for n in detail.notes] == ["Llamar por la tarde"]
    assert [(m.from_applicant, m.text) for m in detail.transcript] == [
        (True, "sí, todo correcto"),
        (False, "¡Gracias! Un reclutador te contactará."),
    ]
    assert detail.transcript[0].sent_at.tzinfo is not None
    assert detail.transcript[0].language is Language.SPANISH
    assert not detail.erased


async def test_the_detail_of_an_unknown_candidate(get_detail: GetCandidateDetail) -> None:
    with pytest.raises(CandidateNotFound):
        await get_detail.execute(CandidateId(uuid4()))


async def test_an_erased_candidate_is_marked_as_such(
    get_detail: GetCandidateDetail, team: dict[str, CandidateId]
) -> None:
    detail = await get_detail.execute(team["erased"])
    assert detail.erased
    assert detail.notes == []
