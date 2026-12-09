"""In-memory fakes for Recruitment's outbound ports, and a builder for candidates."""

import copy
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from uuid import uuid4

from sazon.recruitment.application.dto import CreateCandidateRequest
from sazon.recruitment.application.errors import CandidateNotFound, ConcurrentUpdate
from sazon.recruitment.domain.candidate import Candidate
from sazon.shared_kernel.ids import CandidateId
from sazon.shared_kernel.language import Language

QUALIFIED_AT = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def new_candidate_request(candidate_id: CandidateId | None = None) -> CreateCandidateRequest:
    return CreateCandidateRequest(
        candidate_id=candidate_id or CandidateId(uuid4()),
        qualified_at=QUALIFIED_AT,
        language=Language.SPANISH,
        full_name="Ana García",
        city="Madrid",
        country="ES",
        zone="Vallecas",
        availability=("full_time",),
        shifts=("evening",),
        years_experience=2,
        platforms=("Glovo",),
        start_date=date(2026, 12, 14),
        raw_quotes={"full_name": "soy Ana García"},
        low_confidence=("start_date",),
        summary="Ana tiene experiencia en Glovo.",
    )


@dataclass
class CandidateStore:
    candidates: dict[CandidateId, Candidate] = field(default_factory=dict)
    writes: int = 0


class InMemoryCandidates:
    """Writes go straight to the store, like a repository whose every call commits."""

    def __init__(self, store: CandidateStore | None = None) -> None:
        self.store = store or CandidateStore()

    async def find(self, candidate_id: CandidateId) -> Candidate | None:
        return copy.deepcopy(self.store.candidates.get(candidate_id))

    async def get(self, candidate_id: CandidateId) -> Candidate:
        found = await self.find(candidate_id)
        if found is None:
            raise CandidateNotFound(candidate_id)
        return found

    async def add(self, candidate: Candidate) -> None:
        self.store.candidates[candidate.id] = copy.deepcopy(candidate)
        self.store.writes += 1

    async def save(self, candidate: Candidate) -> None:
        if self.store.candidates[candidate.id].version != candidate.version:
            raise ConcurrentUpdate(candidate.id)
        candidate.version += 1
        self.store.candidates[candidate.id] = copy.deepcopy(candidate)
        self.store.writes += 1
