"""EraseApplicantData: GDPR / LFPDPPP erasure across both contexts, atomically.

A half-erased person is a compliance failure, so the screening and the candidate (if any) are
anonymised in one unit of work.
"""

from sazon.screening.application.ports.outbound import (
    CandidatePipeline,
    Clock,
    ScreeningRepository,
    UnitOfWork,
)
from sazon.shared_kernel.ids import ScreeningId


class EraseApplicantData:
    def __init__(
        self,
        *,
        screenings: ScreeningRepository,
        candidates: CandidatePipeline,
        uow: UnitOfWork,
        clock: Clock,
    ) -> None:
        self._screenings = screenings
        self._candidates = candidates
        self._uow = uow
        self._clock = clock

    async def execute(self, screening_id: ScreeningId) -> None:
        async with self._uow:
            screening = await self._screenings.get(screening_id)
            screening.erase_personal_data(now=self._clock.now())
            await self._screenings.save(screening)
            await self._candidates.erase(screening_id)
            await self._uow.commit()
