"""EraseCandidate: GDPR / LFPDPPP erasure, called alongside Screening's own erasure.

An applicant who never qualified has no candidate, so a missing one is not an error.
"""

from sazon.recruitment.application.ports.outbound import CandidateRepository, Clock
from sazon.shared_kernel.ids import CandidateId


class EraseCandidate:
    def __init__(self, *, candidates: CandidateRepository, clock: Clock) -> None:
        self._candidates = candidates
        self._clock = clock

    async def execute(self, candidate_id: CandidateId) -> None:
        candidate = await self._candidates.find(candidate_id)
        if candidate is None:
            return
        candidate.erase_personal_data(now=self._clock.now())
        await self._candidates.save(candidate)
