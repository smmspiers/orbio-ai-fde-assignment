"""Outbound ports: what the Recruitment application needs from the outside world."""

from datetime import datetime
from typing import Protocol

from sazon.recruitment.application.queries.views import (
    CandidateDetailView,
    CandidateFilter,
    CandidatePage,
    PageRequest,
    PipelineOverviewView,
)
from sazon.recruitment.domain.candidate import Candidate
from sazon.shared_kernel.ids import CandidateId


class CandidateRepository(Protocol):
    """Each call is its own transaction: every Recruitment write changes one candidate. When
    Screening creates or erases a candidate, the repository works inside Screening's
    transaction instead, so both contexts commit or roll back together (architecture.md §3.5a)."""

    async def get(self, candidate_id: CandidateId) -> Candidate:
        """Raises ``CandidateNotFound``."""
        ...

    async def find(self, candidate_id: CandidateId) -> Candidate | None: ...

    async def add(self, candidate: Candidate) -> None: ...

    async def save(self, candidate: Candidate) -> None:
        """Raises ``ConcurrentUpdate`` if the stored version moved on; bumps ``version``."""
        ...


class Clock(Protocol):
    def now(self) -> datetime:
        """Timezone-aware UTC."""
        ...


# ── Read models: the read side's ports, one per query service. Implemented straight over the
# tables (adapters/outbound/read_model/), without loading aggregates.


class CandidateListReadModel(Protocol):
    async def page(self, filter: CandidateFilter, page: PageRequest) -> CandidatePage:
        """Candidates matching ``filter``, sorted and paged. Erased candidates are left out."""
        ...


class CandidateDetailReadModel(Protocol):
    async def find(self, candidate_id: CandidateId) -> CandidateDetailView | None: ...


class PipelineOverviewReadModel(Protocol):
    async def read(self) -> PipelineOverviewView:
        """Counts and cities over candidates that haven't been erased."""
        ...
