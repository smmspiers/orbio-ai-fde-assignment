"""ListCandidates: the recruiter's queue, filtered, sorted and paged."""

from sazon.recruitment.application.ports.outbound import CandidateListReadModel
from sazon.recruitment.application.queries.views import (
    CandidateFilter,
    CandidatePage,
    PageRequest,
)


class ListCandidates:
    def __init__(self, *, candidates: CandidateListReadModel) -> None:
        self._candidates = candidates

    async def execute(
        self, filter: CandidateFilter | None = None, page: PageRequest | None = None
    ) -> CandidatePage:
        return await self._candidates.page(filter or CandidateFilter(), page or PageRequest())
