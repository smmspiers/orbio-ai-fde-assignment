from datetime import timedelta
from uuid import uuid4

import pytest

from sazon.recruitment.domain.candidate import ERASED, Candidate, CandidateProfile
from sazon.recruitment.domain.errors import (
    CandidateErased,
    EmptyNote,
    InvalidTransition,
    ReasonRequired,
)
from sazon.recruitment.domain.status import ALLOWED, PipelineStatus
from sazon.shared_kernel.ids import CandidateId
from support.recruitment_fakes import QUALIFIED_AT, new_candidate_request

NOW = QUALIFIED_AT + timedelta(days=1)
LATER = NOW + timedelta(days=3)


def new_candidate() -> Candidate:
    request = new_candidate_request()
    profile = CandidateProfile(
        full_name=request.full_name,
        language=request.language,
        city=request.city,
        country=request.country,
        zone=request.zone,
        availability=request.availability,
        shifts=request.shifts,
        years_experience=request.years_experience,
        platforms=request.platforms,
        start_date=request.start_date,
        raw_quotes=dict(request.raw_quotes),
        low_confidence=request.low_confidence,
        summary=request.summary,
    )
    return Candidate.from_screening(CandidateId(uuid4()), profile, qualified_at=QUALIFIED_AT)


def test_a_new_candidate_waits_for_a_recruiter() -> None:
    candidate = new_candidate()
    assert candidate.status is PipelineStatus.NEW
    assert candidate.history[0].by is None
    assert candidate.history[0].changed_at == QUALIFIED_AT


def test_the_happy_path_through_the_pipeline() -> None:
    candidate = new_candidate()
    candidate.shortlist(by="marta", now=NOW)
    candidate.schedule_interview(LATER, by="marta", now=NOW)
    candidate.hire(by="marta", now=LATER)
    assert [c.status for c in candidate.history] == [
        PipelineStatus.NEW,
        PipelineStatus.SHORTLISTED,
        PipelineStatus.INTERVIEW,
        PipelineStatus.HIRED,
    ]
    assert candidate.interview_at == LATER


def test_an_interview_can_be_rescheduled() -> None:
    candidate = new_candidate()
    candidate.shortlist(by="marta", now=NOW)
    candidate.schedule_interview(LATER, by="marta", now=NOW)
    candidate.schedule_interview(LATER + timedelta(days=1), by="marta", now=NOW)
    assert candidate.interview_at == LATER + timedelta(days=1)
    assert len(candidate.history) == 3


@pytest.mark.parametrize("status", [PipelineStatus.NEW, PipelineStatus.SHORTLISTED])
def test_only_allowed_moves(status: PipelineStatus) -> None:
    candidate = new_candidate()
    if status is PipelineStatus.SHORTLISTED:
        candidate.shortlist(by="marta", now=NOW)
    with pytest.raises(InvalidTransition):
        candidate.hire(by="marta", now=NOW)


def test_hired_and_rejected_are_final() -> None:
    assert ALLOWED[PipelineStatus.HIRED] == frozenset()
    candidate = new_candidate()
    candidate.reject("no responde", by="marta", now=NOW)
    with pytest.raises(InvalidTransition):
        candidate.shortlist(by="marta", now=NOW)


def test_a_rejection_needs_a_reason() -> None:
    candidate = new_candidate()
    with pytest.raises(ReasonRequired):
        candidate.reject("   ", by="marta", now=NOW)
    candidate.reject("  ya  encontró  trabajo ", by="marta", now=NOW)
    assert candidate.status is PipelineStatus.REJECTED
    assert candidate.rejection_reason == "ya encontró trabajo"


def test_notes() -> None:
    candidate = new_candidate()
    with pytest.raises(EmptyNote):
        candidate.add_note(" ", author="marta", now=NOW)
    note = candidate.add_note("  Llamar por la tarde ", author="marta", now=NOW)
    assert note.text == "Llamar por la tarde"
    assert candidate.notes == [note]


def test_erasure_keeps_counts_but_nothing_personal() -> None:
    candidate = new_candidate()
    candidate.add_note("vive con su madre", author="marta", now=NOW)
    candidate.reject("mencionó su salud", by="marta", now=NOW)

    candidate.erase_personal_data(now=LATER)

    assert candidate.profile.full_name == ERASED
    assert candidate.profile.raw_quotes == {}
    assert candidate.profile.summary is None
    assert candidate.profile.zone is None
    assert candidate.profile.city == "Madrid"  # for analytics by city
    assert candidate.notes == []
    assert candidate.status is PipelineStatus.REJECTED
    assert all(change.reason is None for change in candidate.history)
    with pytest.raises(CandidateErased):
        candidate.add_note("x", author="marta", now=LATER)
