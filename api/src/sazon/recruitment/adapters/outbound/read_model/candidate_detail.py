"""SQL ``CandidateDetailReadModel``: one candidate, with Screening's transcript."""

import sqlalchemy as sa
from sqlmodel import col, select

from sazon.platform.db import Sessions, transaction
from sazon.recruitment.adapters.outbound.persistence.tables import (
    CandidateRow,
    NoteRow,
    StatusChangeRow,
)
from sazon.recruitment.adapters.outbound.read_model.screening_tables import (
    APPLICANT_ROLE,
    screening_message,
)
from sazon.recruitment.adapters.outbound.read_model.views import summary
from sazon.recruitment.application.queries.views import (
    CandidateDetailView,
    NoteView,
    StatusChangeView,
    TranscriptMessageView,
)
from sazon.recruitment.domain.status import PipelineStatus
from sazon.shared_kernel.ids import CandidateId
from sazon.shared_kernel.language import Language


class SqlCandidateDetailReadModel:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def find(self, candidate_id: CandidateId) -> CandidateDetailView | None:
        async with transaction(self._sessions) as session:
            row = await session.get(CandidateRow, candidate_id)
            if row is None:
                return None
            history = (
                await session.exec(
                    select(StatusChangeRow)
                    .where(StatusChangeRow.candidate_id == candidate_id)
                    .order_by(col(StatusChangeRow.position))
                )
            ).all()
            notes = (
                await session.exec(
                    select(NoteRow)
                    .where(NoteRow.candidate_id == candidate_id)
                    .order_by(col(NoteRow.position))
                )
            ).all()
            connection = await session.connection()  # Screening's table, read through Core
            transcript = await connection.execute(
                sa.select(screening_message)
                .where(screening_message.c.screening_id == candidate_id)
                .order_by(screening_message.c.position)
            )
            messages = [
                TranscriptMessageView(
                    from_applicant=m.role == APPLICANT_ROLE,
                    text=m.text,
                    sent_at=m.sent_at,
                    language=Language(m.language),
                )
                for m in transcript
            ]
        return CandidateDetailView(
            candidate=summary(row),
            language=Language(row.language),
            country=row.country,
            summary=row.summary,
            raw_quotes=dict(row.raw_quotes),
            history=[
                StatusChangeView(PipelineStatus(h.status), h.changed_at, h.by, h.reason)
                for h in history
            ],
            notes=[NoteView(n.author, n.text, n.written_at) for n in notes],
            transcript=messages,
            erased=row.erased_at is not None,
        )
