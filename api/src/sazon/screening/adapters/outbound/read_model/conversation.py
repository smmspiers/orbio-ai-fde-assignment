"""SQL ``ConversationReadModel``: one screening's row and its messages, in order."""

from sqlmodel import col, select

from sazon.platform.db import Sessions, transaction
from sazon.screening.adapters.outbound.persistence.tables import MessageRow, ScreeningRow
from sazon.screening.application.queries.views import ConversationMessage, ConversationView
from sazon.screening.domain.criteria import Stage
from sazon.screening.domain.outcome import OutcomeKind
from sazon.screening.domain.screening import Role
from sazon.screening.domain.values import Country
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language


class SqlConversationReadModel:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def find(self, screening_id: ScreeningId) -> ConversationView | None:
        async with transaction(self._sessions) as session:
            row = await session.get(ScreeningRow, screening_id)
            if row is None:
                return None
            messages = (
                await session.exec(
                    select(MessageRow)
                    .where(MessageRow.screening_id == screening_id)
                    .order_by(col(MessageRow.position))
                )
            ).all()
            return ConversationView(
                screening_id=screening_id,
                stage=Stage(row.stage),
                outcome=OutcomeKind(row.outcome_kind) if row.outcome_kind else None,
                language=Language(row.language),
                country=Country(row.country) if row.country else None,
                messages=tuple(
                    ConversationMessage(role=Role(m.role), text=m.text, sent_at=m.sent_at)
                    for m in messages
                ),
            )
