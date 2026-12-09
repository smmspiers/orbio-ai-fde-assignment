"""SQL ``PipelineOverviewReadModel``: counts per status and the cities with candidates."""

from sqlmodel import col, func, select

from sazon.platform.db import Sessions, transaction
from sazon.recruitment.adapters.outbound.persistence.tables import CandidateRow
from sazon.recruitment.application.queries.views import PipelineOverviewView
from sazon.recruitment.domain.status import PipelineStatus


class SqlPipelineOverviewReadModel:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def read(self) -> PipelineOverviewView:
        not_erased = col(CandidateRow.erased_at).is_(None)
        async with transaction(self._sessions) as session:
            counted = (
                await session.exec(
                    select(CandidateRow.status, func.count())
                    .where(not_erased)
                    .group_by(col(CandidateRow.status))
                )
            ).all()
            cities = (
                await session.exec(
                    select(CandidateRow.city)
                    .where(not_erased)
                    .distinct()
                    .order_by(CandidateRow.city)
                )
            ).all()
        counts = dict.fromkeys(PipelineStatus, 0)
        counts.update({PipelineStatus(status): n for status, n in counted})
        return PipelineOverviewView(status_counts=counts, cities=list(cities))
