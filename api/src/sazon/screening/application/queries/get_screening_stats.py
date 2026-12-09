"""GetScreeningStats: the analytics page (APPROACH.md §8, bonus 3).

Completion rate, drop-off by stage, time to a decision and outcomes by city, plus how often a
nudge brings a silent applicant back: the numbers that show whether the agent fixes the
"60% never answer" problem.

Rates are over screenings that have *ended*, so this week's open screenings don't drag them
down; the median and 90th percentile describe durations because a few applicants come back a
day later and would swamp an average.
"""

from collections.abc import Sequence
from statistics import median, quantiles

from sazon.screening.application.ports.outbound import ScreeningStatsReadModel
from sazon.screening.application.queries.views import (
    CityOutcomes,
    DurationStats,
    ScreeningCounts,
    ScreeningStatsView,
    StageDropOff,
    StatsPeriod,
)
from sazon.screening.domain.criteria import Stage
from sazon.screening.domain.outcome import OutcomeKind

DECIDED = (OutcomeKind.QUALIFIED, OutcomeKind.DISQUALIFIED)


class GetScreeningStats:
    def __init__(self, *, stats: ScreeningStatsReadModel) -> None:
        self._stats = stats

    async def execute(self, period: StatsPeriod | None = None) -> ScreeningStatsView:
        period = period or StatsPeriod()
        counts = await self._stats.counts(period)
        outcomes = {kind: counts.outcomes.get(kind, 0) for kind in OutcomeKind}
        ended = sum(outcomes.values())
        decided = sum(outcomes[kind] for kind in DECIDED)
        return ScreeningStatsView(
            period=period,
            started=counts.started,
            in_progress=counts.started - ended,
            outcomes=outcomes,
            completion_rate=_rate(decided, ended),
            qualification_rate=_rate(outcomes[OutcomeKind.QUALIFIED], decided),
            drop_off=_drop_off(counts),
            disqualification_reasons=dict(counts.disqualification_reasons),
            escalation_reasons=dict(counts.escalation_reasons),
            by_city=_by_city(counts),
            time_to_decision=_durations(counts.decision_seconds),
            nudged=counts.nudged,
            nudge_recovery_rate=_rate(counts.nudged_then_decided, counts.nudged),
        )


def _rate(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def _drop_off(counts: ScreeningCounts) -> list[StageDropOff]:
    at = counts.ended_at_stage
    return [
        StageDropOff(
            stage,
            abandoned=at.get((OutcomeKind.ABANDONED, stage), 0),
            opted_out=at.get((OutcomeKind.OPTED_OUT, stage), 0),
        )
        for stage in Stage
    ]


def _by_city(counts: ScreeningCounts) -> list[CityOutcomes]:
    cities = [
        CityOutcomes(
            city,
            started=sum(outcomes.values()),  # in-progress screenings included
            qualified=outcomes.get(OutcomeKind.QUALIFIED, 0),
            disqualified=outcomes.get(OutcomeKind.DISQUALIFIED, 0),
        )
        for city, outcomes in counts.outcomes_by_city.items()
    ]
    # Most screenings first; the unknown bucket last, whatever its size.
    return sorted(cities, key=lambda c: (c.city is None, -c.started, c.city or ""))


def _durations(seconds: Sequence[float]) -> DurationStats | None:
    if not seconds:
        return None
    minutes = sorted(s / 60 for s in seconds)
    p90 = minutes[0] if len(minutes) == 1 else quantiles(minutes, n=10, method="inclusive")[-1]
    return DurationStats(median_minutes=median(minutes), p90_minutes=p90)
