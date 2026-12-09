"""SQL implementation of ``ScreeningRepository``, over SQLModel tables.

Each call is its own transaction, or joins the open unit of work's (``platform.db.transaction``).

Optimistic locking is explicit: ``save`` updates the screening row only ``WHERE version`` is the
version that was loaded, and treats zero rows as a concurrent update. Child rows follow the
aggregate: answers are replaced, messages and nudges are append-only (the transcript is only
rewritten by erasure), and a nudge's primary key makes a duplicate impossible.
"""

from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, func, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from sazon.platform.db import Sessions, transaction
from sazon.screening.adapters.outbound.persistence import mapper
from sazon.screening.adapters.outbound.persistence.tables import (
    AnswerRow,
    MessageRow,
    NudgeRow,
    ScreeningRow,
)
from sazon.screening.application.errors import ConcurrentUpdate, ScreeningNotFound
from sazon.screening.domain.screening import ERASED_TEXT, Screening
from sazon.shared_kernel.ids import ScreeningId


class SqlScreeningRepository:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def get(self, screening_id: ScreeningId) -> Screening:
        async with transaction(self._sessions) as session:
            row = await session.get(ScreeningRow, screening_id)
            if row is None:
                raise ScreeningNotFound(screening_id)
            answers = (
                await session.exec(select(AnswerRow).where(AnswerRow.screening_id == screening_id))
            ).all()
            messages = (
                await session.exec(
                    select(MessageRow).where(MessageRow.screening_id == screening_id)
                )
            ).all()
            nudges = await session.exec(
                select(NudgeRow).where(NudgeRow.screening_id == screening_id)
            )
            return mapper.to_screening(row, list(answers), list(messages), list(nudges.all()))

    async def add(self, screening: Screening) -> None:
        async with transaction(self._sessions) as session:
            session.add(mapper.screening_row(screening, version=screening.version))
            session.add_all(mapper.answer_rows(screening))
            session.add_all(
                mapper.message_row(screening, i) for i in range(len(screening.transcript))
            )
            session.add_all(mapper.nudge_row(screening, i) for i in range(len(screening.nudges)))
            await session.flush()

    async def save(self, screening: Screening) -> None:
        async with transaction(self._sessions) as session:
            new_version = screening.version + 1
            fields = mapper.screening_row(screening, version=new_version).model_dump(exclude={"id"})
            result = await session.exec(
                update(ScreeningRow)
                .where(col(ScreeningRow.id) == screening.id)
                .where(col(ScreeningRow.version) == screening.version)
                .values(**fields)
            )
            if result.rowcount == 0:
                if await session.get(ScreeningRow, screening.id) is None:
                    raise ScreeningNotFound(screening.id)
                raise ConcurrentUpdate(screening.id)

            await session.exec(delete(AnswerRow).where(col(AnswerRow.screening_id) == screening.id))
            session.add_all(mapper.answer_rows(screening))

            stored_messages = await _count(session, MessageRow, screening.id)
            session.add_all(
                mapper.message_row(screening, i)
                for i in range(stored_messages, len(screening.transcript))
            )
            if screening.erased_at is not None:
                await session.exec(
                    update(MessageRow)
                    .where(col(MessageRow.screening_id) == screening.id)
                    .values(text=ERASED_TEXT)
                )

            stored_nudges = await _count(session, NudgeRow, screening.id)
            session.add_all(
                mapper.nudge_row(screening, i) for i in range(stored_nudges, len(screening.nudges))
            )
            try:
                await session.flush()
            except IntegrityError as duplicate:
                raise ConcurrentUpdate(screening.id) from duplicate
            session.expire_all()  # rows changed by Core statements; don't serve stale ones
            screening.version = new_version

    async def awaiting_reply(self, silent_since: datetime) -> Sequence[ScreeningId]:
        async with transaction(self._sessions) as session:
            ids = await session.exec(
                select(ScreeningRow.id)
                .where(col(ScreeningRow.awaiting_reply_since) <= silent_since)
                .order_by(col(ScreeningRow.awaiting_reply_since))
            )
            return [ScreeningId(i) for i in ids]


async def _count(
    session: AsyncSession, table: type[MessageRow] | type[NudgeRow], screening_id: ScreeningId
) -> int:
    return (
        await session.exec(
            select(func.count()).select_from(table).where(table.screening_id == screening_id)
        )
    ).one()
