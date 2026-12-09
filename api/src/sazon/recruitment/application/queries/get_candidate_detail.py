"""GetCandidateDetail: one candidate, with their answers, history, notes and transcript."""

from sazon.recruitment.application.errors import CandidateNotFound
from sazon.recruitment.application.ports.outbound import CandidateDetailReadModel
from sazon.recruitment.application.queries.views import CandidateDetailView
from sazon.shared_kernel.ids import CandidateId


class GetCandidateDetail:
    def __init__(self, *, details: CandidateDetailReadModel) -> None:
        self._details = details

    async def execute(self, candidate_id: CandidateId) -> CandidateDetailView:
        detail = await self._details.find(candidate_id)
        if detail is None:
            raise CandidateNotFound(candidate_id)
        return detail
