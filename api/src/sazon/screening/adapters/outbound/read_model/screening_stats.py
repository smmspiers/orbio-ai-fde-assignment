"""SQL ``ScreeningStatsReadModel``: the analytics ``GROUP BY``s over Screening's own tables.

Everything is portable SQL (SQLite now, Postgres later). The city comes from the location
answer's JSON through SQLAlchemy's JSON path operator, which both databases support; erasure
deletes answers, so erased screenings land in the "no city" bucket.
"""

from collections import defaultdict
from datetime import UTC, datetime, time, timedelta

from sqlalchemy import ColumnElement, and_
from sqlmodel import col, func, select

from sazon.platform.db import Sessions, transaction
from sazon.screening.adapters.outbound.persistence.tables import AnswerRow, NudgeRow, ScreeningRow
from sazon.screening.application.queries.views import ScreeningCounts, StatsPeriod
from sazon.screening.domain.criteria import Criterion, Stage
from sazon.screening.domain.outcome import DisqualificationReason, EscalationReason, OutcomeKind

DECIDED = [OutcomeKind.QUALIFIED, OutcomeKind.DISQUALIFIED]
STOPPED = [OutcomeKind.ABANDONED, OutcomeKind.OPTED_OUT]


class SqlScreeningStatsReadModel:
    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def counts(self, period: StatsPeriod) -> ScreeningCounts:
        in_period = _in_period(period)
        kind = col(ScreeningRow.outcome_kind)
        async with transaction(self._sessions) as session:
            started = (
                await session.exec(select(func.count()).select_from(ScreeningRow).where(*in_period))
            ).one()
            outcomes = (
                await session.exec(
                    select(kind, func.count()).where(*in_period, kind.is_not(None)).group_by(kind)
                )
            ).all()
            stopped = (
                await session.exec(
                    select(kind, ScreeningRow.outcome_stage, func.count())
                    .where(*in_period, kind.in_(STOPPED))
                    .group_by(kind, col(ScreeningRow.outcome_stage))
                )
            ).all()
            disqualified = (
                await session.exec(
                    select(ScreeningRow.disqualification_reason, func.count())
                    .where(*in_period, col(ScreeningRow.disqualification_reason).is_not(None))
                    .group_by(col(ScreeningRow.disqualification_reason))
                )
            ).all()
            escalated = (
                await session.exec(
                    select(ScreeningRow.escalation_reason, func.count())
                    .where(*in_period, col(ScreeningRow.escalation_reason).is_not(None))
                    .group_by(col(ScreeningRow.escalation_reason))
                )
            ).all()
            city = col(AnswerRow.value)["city"].as_string()
            by_city = (
                await session.exec(
                    select(city, kind, func.count())
                    .select_from(ScreeningRow)
                    .outerjoin(
                        AnswerRow,
                        and_(
                            col(AnswerRow.screening_id) == col(ScreeningRow.id),
                            col(AnswerRow.criterion) == Criterion.LOCATION,
                        ),
                    )
                    .where(*in_period)
                    .group_by(city, kind)
                )
            ).all()
            decisions = (
                await session.exec(
                    select(ScreeningRow.started_at, ScreeningRow.outcome_decided_at).where(
                        *in_period, kind.in_(DECIDED)
                    )
                )
            ).all()
            nudged_ids = select(NudgeRow.screening_id).distinct().scalar_subquery()
            nudged = (
                await session.exec(
                    select(func.count())
                    .select_from(ScreeningRow)
                    .where(*in_period, col(ScreeningRow.id).in_(nudged_ids))
                )
            ).one()
            nudged_then_decided = (
                await session.exec(
                    select(func.count())
                    .select_from(ScreeningRow)
                    .where(*in_period, col(ScreeningRow.id).in_(nudged_ids), kind.in_(DECIDED))
                )
            ).one()

        cities: dict[str | None, dict[OutcomeKind | None, int]] = defaultdict(dict)
        for name, outcome, n in by_city:
            cities[name][OutcomeKind(outcome) if outcome else None] = n
        return ScreeningCounts(
            started=started,
            outcomes={OutcomeKind(k): n for k, n in outcomes},
            ended_at_stage={(OutcomeKind(k), Stage(s)): n for k, s, n in stopped if s},
            disqualification_reasons={DisqualificationReason(r): n for r, n in disqualified if r},
            escalation_reasons={EscalationReason(r): n for r, n in escalated if r},
            outcomes_by_city=dict(cities),
            decision_seconds=[
                (decided - began).total_seconds() for began, decided in decisions if decided
            ],
            nudged=nudged,
            nudged_then_decided=nudged_then_decided,
        )


def _in_period(period: StatsPeriod) -> list[ColumnElement[bool]]:
    started_at = col(ScreeningRow.started_at)
    conditions: list[ColumnElement[bool]] = []
    if period.started_from:
        conditions.append(started_at >= datetime.combine(period.started_from, time.min, UTC))
    if period.started_to:
        end = datetime.combine(period.started_to + timedelta(days=1), time.min, UTC)
        conditions.append(started_at < end)
    return conditions
