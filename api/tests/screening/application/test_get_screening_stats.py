from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from sazon.screening.application.queries.get_screening_stats import GetScreeningStats
from sazon.screening.application.queries.views import (
    CityOutcomes,
    ScreeningCounts,
    StageDropOff,
    StatsPeriod,
)
from sazon.screening.domain.criteria import Stage
from sazon.screening.domain.outcome import DisqualificationReason, OutcomeKind

Q, D, A, OPT = (
    OutcomeKind.QUALIFIED,
    OutcomeKind.DISQUALIFIED,
    OutcomeKind.ABANDONED,
    OutcomeKind.OPTED_OUT,
)


class FakeStats:
    def __init__(self, counts: ScreeningCounts) -> None:
        self.counts_ = counts
        self.asked: list[StatsPeriod] = []

    async def counts(self, period: StatsPeriod) -> ScreeningCounts:
        self.asked.append(period)
        return self.counts_


EMPTY = ScreeningCounts(
    started=0,
    outcomes={},
    ended_at_stage={},
    disqualification_reasons={},
    escalation_reasons={},
    outcomes_by_city={},
    decision_seconds=[],
    nudged=0,
    nudged_then_decided=0,
)


def counts(**changes: Any) -> ScreeningCounts:
    return replace(EMPTY, **changes)


async def test_no_screenings_means_no_rates_rather_than_zeroes() -> None:
    stats = await GetScreeningStats(stats=FakeStats(counts())).execute()
    assert stats.started == 0
    assert stats.completion_rate is None
    assert stats.qualification_rate is None
    assert stats.time_to_decision is None
    assert stats.nudge_recovery_rate is None
    assert stats.outcomes == dict.fromkeys(OutcomeKind, 0)


async def test_rates_are_over_screenings_that_have_ended() -> None:
    fake = FakeStats(
        counts(started=10, outcomes={Q: 3, D: 1, A: 3, OPT: 1}, nudged=4, nudged_then_decided=1)
    )
    stats = await GetScreeningStats(stats=fake).execute()
    assert stats.in_progress == 2
    assert stats.completion_rate == 4 / 8  # the two still open don't count against it
    assert stats.qualification_rate == 3 / 4
    assert stats.nudge_recovery_rate == 1 / 4


async def test_the_drop_off_funnel_lists_every_stage_in_order() -> None:
    fake = FakeStats(counts(ended_at_stage={(A, Stage.LOCATION): 2, (OPT, Stage.CONSENT): 1}))
    drop_off = (await GetScreeningStats(stats=fake).execute()).drop_off
    assert [d.stage for d in drop_off] == list(Stage)
    assert drop_off[0] == StageDropOff(Stage.CONSENT, abandoned=0, opted_out=1)
    assert StageDropOff(Stage.LOCATION, abandoned=2, opted_out=0) in drop_off


async def test_cities_busiest_first_and_unknown_last() -> None:
    fake = FakeStats(
        counts(
            outcomes_by_city={
                None: {Q: 9},
                "Valencia": {Q: 1},
                "Madrid": {Q: 2, D: 1, None: 1},
            }
        )
    )
    assert (await GetScreeningStats(stats=fake).execute()).by_city == [
        CityOutcomes("Madrid", started=4, qualified=2, disqualified=1),
        CityOutcomes("Valencia", started=1, qualified=1, disqualified=0),
        CityOutcomes(None, started=9, qualified=9, disqualified=0),
    ]


@pytest.mark.parametrize(
    ("seconds", "median", "p90"),
    [
        ([600], 10, 10),
        ([60 * m for m in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10)], 5.5, 9.1),
        ([300, 300, 300, 86_400], 5, 1009.5),  # one came back a day later
    ],
)
async def test_time_to_decision(seconds: list[float], median: float, p90: float) -> None:
    stats = await GetScreeningStats(stats=FakeStats(counts(decision_seconds=seconds))).execute()
    assert stats.time_to_decision is not None
    assert stats.time_to_decision.median_minutes == median
    assert stats.time_to_decision.p90_minutes == p90


async def test_reasons_and_period_pass_through() -> None:
    fake = FakeStats(counts(disqualification_reasons={DisqualificationReason.NO_LICENCE: 2}))
    period = StatsPeriod(started_from=date(2026, 12, 1), started_to=date(2026, 12, 7))
    stats = await GetScreeningStats(stats=fake).execute(period)
    assert stats.disqualification_reasons == {DisqualificationReason.NO_LICENCE: 2}
    assert stats.period == period
    assert fake.asked == [period]


def test_a_period_cannot_end_before_it_starts() -> None:
    with pytest.raises(ValueError, match="ends before"):
        StatsPeriod(started_from=date(2026, 12, 7), started_to=date(2026, 12, 1))
