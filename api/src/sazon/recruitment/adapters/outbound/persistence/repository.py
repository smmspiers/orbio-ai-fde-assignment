"""SQL implementation of ``CandidateRepository``.

Each call is its own transaction, or joins the open unit of work's (``platform.db.transaction``):
Screening's, when it creates or erases a candidate.

Optimistic locking as in Screening: ``save`` updates the row only ``WHERE version`` is the one
that was loaded. A candidate has a handful of status changes and notes, so ``save`` rewrites
its child rows rather than diffing them.
"""

from sqlalchemy import delete, update
from sqlmodel import col, select

from sazon.platform.db import Sessions, transaction
from sazon.recruitment.adapters.outbound.persistence import mapper
from sazon.recruitment.adapters.outbound.persistence.tables import (
    CandidateRow,
    NoteRow,
    StatusChangeRow,
)
from sazon.recruitment.application.errors import CandidateNotFound, ConcurrentUpdate
from sazon.recruitment.domain.candidate import Candidate
from sazon.shared_kernel.ids import CandidateId


class SqlCandidateRepository:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def get(self, candidate_id: CandidateId) -> Candidate:
        candidate = await self.find(candidate_id)
        if candidate is None:
            raise CandidateNotFound(candidate_id)
        return candidate

    async def find(self, candidate_id: CandidateId) -> Candidate | None:
        async with transaction(self._sessions) as session:
            row = await session.get(CandidateRow, candidate_id)
            if row is None:
                return None
            history = (
                await session.exec(
                    select(StatusChangeRow).where(StatusChangeRow.candidate_id == candidate_id)
                )
            ).all()
            notes = await session.exec(select(NoteRow).where(NoteRow.candidate_id == candidate_id))
            return mapper.to_candidate(row, list(history), list(notes.all()))

    async def add(self, candidate: Candidate) -> None:
        async with transaction(self._sessions) as session:
            session.add(mapper.candidate_row(candidate, version=candidate.version))
            session.add_all(mapper.child_rows(candidate))
            await session.flush()

    async def save(self, candidate: Candidate) -> None:
        async with transaction(self._sessions) as session:
            new_version = candidate.version + 1
            row = mapper.candidate_row(candidate, version=new_version)
            result = await session.exec(
                update(CandidateRow)
                .where(col(CandidateRow.id) == candidate.id)
                .where(col(CandidateRow.version) == candidate.version)
                .values(**row.model_dump(exclude={"id"}))
            )
            if result.rowcount == 0:
                if await session.get(CandidateRow, candidate.id) is None:
                    raise CandidateNotFound(candidate.id)
                raise ConcurrentUpdate(candidate.id)
            for table in (StatusChangeRow, NoteRow):
                await session.exec(delete(table).where(col(table.candidate_id) == candidate.id))
            session.add_all(mapper.child_rows(candidate))
            await session.flush()
            session.expire_all()  # rows changed by Core statements; don't serve stale ones
            candidate.version = new_version
