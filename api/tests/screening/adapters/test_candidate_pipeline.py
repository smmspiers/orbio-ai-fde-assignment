"""Screening → Recruitment through the real adapters: one transaction across both contexts."""

from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from sazon.bootstrap import candidate_pipeline_on
from sazon.platform.db import Sessions, SqlUnitOfWork, make_sessions
from sazon.recruitment.adapters.outbound.persistence.repository import SqlCandidateRepository
from sazon.recruitment.domain.candidate import ERASED
from sazon.recruitment.domain.status import PipelineStatus
from sazon.screening.adapters.outbound.candidate_pipeline import RecruitmentPipeline, to_request
from sazon.screening.adapters.outbound.persistence.repository import SqlScreeningRepository
from sazon.screening.application.dto import QualifiedApplicant
from sazon.screening.application.use_cases.erase_applicant_data import EraseApplicantData
from sazon.shared_kernel.ids import CandidateId
from support.database import migrated_engine
from support.fakes import FixedClock
from support.screening_builders import NOW, fully_answered


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    engine = migrated_engine(tmp_path)
    yield engine
    await engine.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> Sessions:
    return make_sessions(engine)


@pytest.fixture
def pipeline(sessions: Sessions, engine: AsyncEngine) -> RecruitmentPipeline:
    return candidate_pipeline_on(sessions, FixedClock(NOW))


def qualified() -> QualifiedApplicant:
    screening = fully_answered()
    screening.confirm_recap(now=NOW)
    return QualifiedApplicant.of(screening, summary="Ana, 2 años en Glovo.")


def test_the_translation_keeps_everything_the_recruiter_needs() -> None:
    applicant = qualified()
    request = to_request(applicant)
    assert request.candidate_id == applicant.screening_id
    assert (request.full_name, request.city, request.zone) == ("Ana García", "Madrid", "Vallecas")
    assert request.start_date == date(2026, 12, 14)
    assert request.raw_quotes["full_name"] == "Ana García"
    assert request.summary == "Ana, 2 años en Glovo."


@pytest.mark.parametrize("committed", [True, False])
async def test_the_candidate_is_created_in_screenings_transaction(
    sessions: Sessions, engine: AsyncEngine, pipeline: RecruitmentPipeline, *, committed: bool
) -> None:
    applicant = qualified()
    async with SqlUnitOfWork(sessions) as uow:
        await pipeline.submit(applicant)
        if committed:
            await uow.commit()

    candidate = await SqlCandidateRepository(sessions).find(CandidateId(applicant.screening_id))
    if committed:
        assert candidate is not None
        assert candidate.status is PipelineStatus.NEW
    else:
        assert candidate is None


async def test_erasing_an_applicant_erases_their_candidate_too(
    sessions: Sessions, engine: AsyncEngine, pipeline: RecruitmentPipeline
) -> None:
    screening = fully_answered()
    screening.confirm_recap(now=NOW)
    screenings = SqlScreeningRepository(sessions)
    await screenings.add(screening)
    await pipeline.submit(QualifiedApplicant.of(screening, summary=None))

    await EraseApplicantData(
        screenings=screenings,
        candidates=pipeline,
        uow=SqlUnitOfWork(sessions),
        clock=FixedClock(NOW),
    ).execute(screening.id)

    candidate = await SqlCandidateRepository(sessions).get(CandidateId(screening.id))
    assert candidate.profile.full_name == ERASED
