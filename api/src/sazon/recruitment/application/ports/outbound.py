"""Outbound ports: what the Recruitment application needs from the outside world."""

from datetime import datetime
from typing import Protocol

from sazon.recruitment.domain.candidate import Candidate
from sazon.shared_kernel.ids import CandidateId


class CandidateRepository(Protocol):
    """Each call is its own transaction: every Recruitment write changes one candidate. When
    Screening creates or erases a candidate, the repository works inside Screening's
    transaction instead, so both contexts commit or roll back together (APPROACH.md §3.5a)."""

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
