"""CreateCandidate: a qualified applicant enters the recruiter's queue.

Idempotent: Screening submits a candidate once, but a retried turn or a re-run after a crash must
not create a second one or reset a candidate the recruiter has already moved on.
"""

from sazon.recruitment.application.dto import CreateCandidateRequest
from sazon.recruitment.application.ports.outbound import CandidateRepository
from sazon.recruitment.domain.candidate import Candidate, CandidateProfile


class CreateCandidate:
    def __init__(self, *, candidates: CandidateRepository) -> None:
        self._candidates = candidates

    async def execute(self, request: CreateCandidateRequest) -> None:
        if await self._candidates.find(request.candidate_id) is not None:
            return
        candidate = Candidate.from_screening(
            request.candidate_id, _profile(request), qualified_at=request.qualified_at
        )
        await self._candidates.add(candidate)


def _profile(request: CreateCandidateRequest) -> CandidateProfile:
    return CandidateProfile(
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
