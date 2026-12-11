"""``CandidatePipeline`` → Recruitment: the one adapter that crosses between the contexts.

It is the anti-corruption layer (architecture.md §3.2): it translates Screening's
``QualifiedApplicant`` into Recruitment's ``CreateCandidateRequest`` and calls Recruitment's
inbound ports, so neither domain knows about the other. Recruitment's repository joins
Screening's open unit of work, so the candidate is created in the same transaction that qualifies
the applicant. import-linter allows this module, and only this module, to import Recruitment.
"""

from sazon.recruitment.application.dto import CreateCandidateRequest
from sazon.recruitment.application.ports.inbound import CreateCandidatePort, EraseCandidatePort
from sazon.screening.application.dto import QualifiedApplicant
from sazon.shared_kernel.ids import CandidateId, ScreeningId


class RecruitmentPipeline:
    def __init__(self, *, create: CreateCandidatePort, erase: EraseCandidatePort) -> None:
        self._create = create
        self._erase = erase

    async def submit(self, applicant: QualifiedApplicant) -> None:
        await self._create.execute(to_request(applicant))

    async def erase(self, screening_id: ScreeningId) -> None:
        await self._erase.execute(CandidateId(screening_id))


def to_request(applicant: QualifiedApplicant) -> CreateCandidateRequest:
    return CreateCandidateRequest(
        candidate_id=CandidateId(applicant.screening_id),
        qualified_at=applicant.qualified_at,
        language=applicant.language,
        full_name=applicant.full_name,
        city=applicant.city,
        country=applicant.country,
        zone=applicant.zone,
        availability=applicant.availability,
        shifts=applicant.shifts,
        years_experience=applicant.years_experience,
        platforms=applicant.platforms,
        start_date=applicant.start_date,
        raw_quotes=dict(applicant.raw_quotes),
        low_confidence=applicant.low_confidence,
        summary=applicant.summary,
    )
