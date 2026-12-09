"""Recruitment's SQL repositories, against SQLite built by the migrations."""

import asyncio
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from sazon.platform.db import Sessions, SqlUnitOfWork, make_sessions
from sazon.recruitment.adapters.outbound.persistence.repository import SqlCandidateRepository
from sazon.recruitment.application.errors import CandidateNotFound, ConcurrentUpdate
from sazon.recruitment.application.use_cases.create_candidate import CreateCandidate
from sazon.shared_kernel.ids import CandidateId
from support.database import migrated_engine
from support.recruitment_fakes import QUALIFIED_AT, new_candidate_request

NOW = QUALIFIED_AT + timedelta(days=1)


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


async def created(candidates: SqlCandidateRepository) -> CandidateId:
    request = new_candidate_request()
    await CreateCandidate(candidates=candidates).execute(request)
    return request.candidate_id


async def test_a_candidate_round_trips_with_history_and_notes(
    candidates: SqlCandidateRepository,
) -> None:
    candidate_id = await created(candidates)
    candidate = await candidates.get(candidate_id)
    candidate.add_note("Muy puntual", author="marta", now=NOW)
    candidate.shortlist(by="marta", now=NOW)
    candidate.schedule_interview(NOW + timedelta(days=2), by="marta", now=NOW)
    await candidates.save(candidate)

    loaded = await candidates.get(candidate_id)
    assert vars(loaded) == vars(candidate)
    assert loaded.version == 1
    assert loaded.history[0].changed_at.tzinfo is not None


async def test_erasure_rewrites_the_stored_rows(candidates: SqlCandidateRepository) -> None:
    candidate_id = await created(candidates)
    candidate = await candidates.get(candidate_id)
    candidate.add_note("vive en Vallecas", author="marta", now=NOW)
    candidate.reject("se mudó", by="marta", now=NOW)
    await candidates.save(candidate)
    candidate.erase_personal_data(now=NOW)
    await candidates.save(candidate)

    loaded = await candidates.get(candidate_id)
    assert loaded.notes == []
    assert loaded.rejection_reason is None
    assert loaded.profile.raw_quotes == {}


async def test_a_stale_copy_cannot_overwrite_a_newer_one(
    candidates: SqlCandidateRepository,
) -> None:
    candidate_id = await created(candidates)
    first, second = await candidates.get(candidate_id), await candidates.get(candidate_id)
    first.shortlist(by="marta", now=NOW)
    second.reject("duplicado", by="luis", now=NOW)
    await candidates.save(first)
    with pytest.raises(ConcurrentUpdate):
        await candidates.save(second)


async def test_unknown_candidates(candidates: SqlCandidateRepository) -> None:
    assert await candidates.find(CandidateId(new_candidate_request().candidate_id)) is None
    with pytest.raises(CandidateNotFound):
        await candidates.get(CandidateId(new_candidate_request().candidate_id))


@pytest.mark.parametrize("outer_commits", [True, False])
async def test_inside_a_unit_of_work_the_repository_joins_its_transaction(
    sessions: Sessions,
    engine: AsyncEngine,
    candidates: SqlCandidateRepository,
    *,
    outer_commits: bool,
) -> None:
    """How Screening creates a candidate: inside its own transaction."""
    request = new_candidate_request()
    async with SqlUnitOfWork(sessions) as uow:
        await CreateCandidate(candidates=candidates).execute(request)
        if outer_commits:
            await uow.commit()
    found = await candidates.find(request.candidate_id)
    assert (found is not None) is outer_commits


async def test_concurrent_decisions_on_one_candidate(candidates: SqlCandidateRepository) -> None:
    """Two recruiters at once: one wins, the other's stale save is refused, not mixed in."""
    candidate_id = await created(candidates)
    loaded = asyncio.Barrier(2)
    outcomes: list[str] = []

    async def note(text: str) -> None:
        try:
            candidate = await candidates.get(candidate_id)
            await loaded.wait()  # both have read the same version
            candidate.add_note(text, author="marta", now=NOW)
            await candidates.save(candidate)
            outcomes.append("saved")
        except ConcurrentUpdate:
            outcomes.append("refused")
        except Exception as error:
            outcomes.append(repr(error))

    async with asyncio.timeout(10), asyncio.TaskGroup() as recruiters:
        for text in ("one", "two"):
            recruiters.create_task(note(text))

    assert sorted(outcomes) == ["refused", "saved"]
    assert len((await candidates.get(candidate_id)).notes) == 1
