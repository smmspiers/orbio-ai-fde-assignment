from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from sazon.recruitment.application.dto import (
    AddNoteRequest,
    HireRequest,
    RejectRequest,
    ScheduleInterviewRequest,
    ShortlistRequest,
)
from sazon.recruitment.application.errors import CandidateNotFound
from sazon.recruitment.application.use_cases.create_candidate import CreateCandidate
from sazon.recruitment.application.use_cases.erase_candidate import EraseCandidate
from sazon.recruitment.application.use_cases.recruiter_decisions import (
    AddRecruiterNote,
    HireCandidate,
    RejectCandidate,
    ScheduleInterview,
    ShortlistCandidate,
)
from sazon.recruitment.domain.candidate import ERASED
from sazon.recruitment.domain.errors import InvalidTransition, ReasonRequired
from sazon.recruitment.domain.status import PipelineStatus
from sazon.shared_kernel.ids import CandidateId
from support.recruitment_fakes import InMemoryCandidates, new_candidate_request

NOW = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)


class FixedClock:
    def now(self) -> datetime:
        return NOW


@pytest.fixture
def candidates() -> InMemoryCandidates:
    return InMemoryCandidates()


async def created(candidates: InMemoryCandidates) -> CandidateId:
    request = new_candidate_request()
    await CreateCandidate(candidates=candidates).execute(request)
    return request.candidate_id


async def test_creating_a_candidate_copies_the_screening(candidates: InMemoryCandidates) -> None:
    candidate_id = await created(candidates)
    candidate = candidates.store.candidates[candidate_id]
    assert candidate.status is PipelineStatus.NEW
    assert candidate.profile.full_name == "Ana García"
    assert candidate.profile.low_confidence == ("start_date",)


async def test_creating_the_same_candidate_twice_changes_nothing(
    candidates: InMemoryCandidates,
) -> None:
    request = new_candidate_request()
    await CreateCandidate(candidates=candidates).execute(request)
    await ShortlistCandidate(candidates=candidates, clock=FixedClock()).execute(
        ShortlistRequest(request.candidate_id, "marta")
    )
    await CreateCandidate(candidates=candidates).execute(replace(request, full_name="Otra Persona"))
    candidate = candidates.store.candidates[request.candidate_id]
    assert candidate.status is PipelineStatus.SHORTLISTED
    assert candidate.profile.full_name == "Ana García"


async def test_a_recruiter_takes_a_candidate_through_the_pipeline(
    candidates: InMemoryCandidates,
) -> None:
    candidate_id, clock = await created(candidates), FixedClock()
    interview = NOW + timedelta(days=2)
    await ShortlistCandidate(candidates=candidates, clock=clock).execute(
        ShortlistRequest(candidate_id, "marta")
    )
    await ScheduleInterview(candidates=candidates, clock=clock).execute(
        ScheduleInterviewRequest(candidate_id, "marta", interview)
    )
    await AddRecruiterNote(candidates=candidates, clock=clock).execute(
        AddNoteRequest(candidate_id, "marta", "Muy puntual")
    )
    await HireCandidate(candidates=candidates, clock=clock).execute(
        HireRequest(candidate_id, "marta")
    )

    candidate = candidates.store.candidates[candidate_id]
    assert candidate.status is PipelineStatus.HIRED
    assert candidate.interview_at == interview
    assert [n.text for n in candidate.notes] == ["Muy puntual"]
    assert candidate.history[-1].by == "marta"
    assert candidate.version == 4


async def test_a_rule_violation_saves_nothing(candidates: InMemoryCandidates) -> None:
    candidate_id = await created(candidates)
    writes = candidates.store.writes
    with pytest.raises(InvalidTransition):
        await HireCandidate(candidates=candidates, clock=FixedClock()).execute(
            HireRequest(candidate_id, "marta")
        )
    with pytest.raises(ReasonRequired):
        await RejectCandidate(candidates=candidates, clock=FixedClock()).execute(
            RejectRequest(candidate_id, "marta", "")
        )
    assert candidates.store.writes == writes


async def test_deciding_on_an_unknown_candidate(candidates: InMemoryCandidates) -> None:
    with pytest.raises(CandidateNotFound):
        await ShortlistCandidate(candidates=candidates, clock=FixedClock()).execute(
            ShortlistRequest(CandidateId(uuid4()), "marta")
        )


async def test_erasure(candidates: InMemoryCandidates) -> None:
    candidate_id = await created(candidates)
    await EraseCandidate(candidates=candidates, clock=FixedClock()).execute(candidate_id)
    candidate = candidates.store.candidates[candidate_id]
    assert candidate.profile.full_name == ERASED
    assert candidate.erased_at == NOW


async def test_erasing_someone_who_never_qualified_is_fine(candidates: InMemoryCandidates) -> None:
    await EraseCandidate(candidates=candidates, clock=FixedClock()).execute(CandidateId(uuid4()))
    assert candidates.store.candidates == {}
