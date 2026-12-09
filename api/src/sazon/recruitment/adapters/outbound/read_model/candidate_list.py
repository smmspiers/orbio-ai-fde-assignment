"""SQL ``CandidateListReadModel``: the recruiter's queue."""

from collections.abc import Mapping
from datetime import UTC, datetime, time, timedelta
from typing import Any

from sqlalchemy import ColumnElement
from sqlmodel import col, func, select

from sazon.platform.db import Sessions, transaction
from sazon.recruitment.adapters.outbound.persistence.tables import CandidateRow
from sazon.recruitment.adapters.outbound.read_model.views import summary
from sazon.recruitment.application.queries.views import (
    CandidateFilter,
    CandidatePage,
    CandidateSort,
    PageRequest,
)

SORTS: Mapping[CandidateSort, tuple[Any, ...]] = {
    CandidateSort.NEWEST: (col(CandidateRow.qualified_at).desc(),),
    CandidateSort.START_DATE: (col(CandidateRow.start_date), col(CandidateRow.qualified_at)),
    CandidateSort.EXPERIENCE: (
        col(CandidateRow.years_experience).desc(),
        col(CandidateRow.qualified_at).desc(),
    ),
}


class SqlCandidateListReadModel:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def page(self, filter: CandidateFilter, page: PageRequest) -> CandidatePage:
        conditions = _conditions(filter)
        async with transaction(self._sessions) as session:
            total = (
                await session.exec(
                    select(func.count()).select_from(CandidateRow).where(*conditions)
                )
            ).one()
            rows = (
                await session.exec(
                    select(CandidateRow)
                    .where(*conditions)
                    .order_by(*SORTS[page.sort], col(CandidateRow.id))
                    .limit(page.limit)
                    .offset(page.offset)
                )
            ).all()
        return CandidatePage(
            items=[summary(row) for row in rows],
            total=total,
            limit=page.limit,
            offset=page.offset,
        )


def _conditions(filter: CandidateFilter) -> list[ColumnElement[bool]]:
    conditions: list[ColumnElement[bool]] = [col(CandidateRow.erased_at).is_(None)]
    if filter.statuses:
        conditions.append(col(CandidateRow.status).in_(sorted(filter.statuses)))
    if filter.city:
        conditions.append(func.lower(CandidateRow.city) == filter.city.casefold())
    if filter.qualified_from:
        start = datetime.combine(filter.qualified_from, time.min, tzinfo=UTC)
        conditions.append(col(CandidateRow.qualified_at) >= start)
    if filter.qualified_to:
        end = datetime.combine(filter.qualified_to + timedelta(days=1), time.min, tzinfo=UTC)
        conditions.append(col(CandidateRow.qualified_at) < end)
    if filter.search and (term := filter.search.strip()):
        pattern = "%" + term.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
        conditions.append(col(CandidateRow.full_name).ilike(pattern, escape="\\"))
    if filter.needs_review:
        conditions.append(func.json_array_length(CandidateRow.low_confidence) > 0)
    return conditions
