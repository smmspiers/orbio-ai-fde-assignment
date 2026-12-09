"""The analytics read model and route over real screenings saved to SQLite."""

from collections.abc import AsyncIterator, Callable
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from sazon.platform.db import Sessions, make_sessions
from sazon.screening.adapters.inbound.http import analytics_router
from sazon.screening.adapters.outbound.persistence.repository import SqlScreeningRepository
from sazon.screening.adapters.outbound.read_model.screening_stats import (
    SqlScreeningStatsReadModel,
)
from sazon.screening.application.queries.get_screening_stats import GetScreeningStats
from sazon.screening.application.queries.views import StatsPeriod
from sazon.screening.domain.criteria import Stage
from sazon.screening.domain.outcome import DisqualificationReason, EscalationReason, OutcomeKind
from sazon.screening.domain.screening import Screening
from sazon.screening.domain.values import Answer
from sazon.shared_kernel.ids import ScreeningId
from support.database import migrated_engine
from support.screening_builders import (
    NOW,
    all_answers,
    fully_answered,
    licence,
    lisbon,
    madrid,
    name,
    new_screening,
)

MINUTE = timedelta(minutes=1)
Q, D, A, OPT, E = (
    OutcomeKind.QUALIFIED,
    OutcomeKind.DISQUALIFIED,
    OutcomeKind.ABANDONED,
    OutcomeKind.OPTED_OUT,
    OutcomeKind.ESCALATED,
)


@pytest.fixture
async def engine(tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    engine = migrated_engine(tmp_path)
    yield engine
    await engine.dispose()


@pytest.fixture
def sessions(engine: AsyncEngine) -> Sessions:
    return make_sessions(engine)


def qualified(after: timedelta) -> Screening:
    screening = fully_answered()
    screening.confirm_recap(now=NOW + after)
    return screening


def nudged_then_qualified() -> Screening:
    screening = new_screening()
    screening.record_nudge(1, "¿Sigues ahí?", now=NOW + 60 * MINUTE)
    for answer in all_answers():
        screening.record_answer(answer, now=NOW + 100 * MINUTE)
    screening.confirm_recap(now=NOW + 120 * MINUTE)
    return screening


def answered(*answers: Callable[[], Answer], after: timedelta = MINUTE) -> Screening:
    screening = new_screening()
    for answer in answers:
        screening.record_answer(answer(), now=NOW + after)
    return screening


def abandoned_at_availability() -> Screening:
    screening = answered(name, licence, madrid)
    screening.record_nudge(1, "¿Sigues ahí?", now=NOW + 120 * MINUTE)
    screening.record_nudge(2, "¿Sigues ahí?", now=NOW + 24 * 60 * MINUTE)
    screening.abandon(now=NOW + 72 * 60 * MINUTE)
    return screening


def declined_consent() -> Screening:
    screening = new_screening(consent=False)
    screening.decline_consent(now=NOW + MINUTE)
    return screening


def escalated() -> Screening:
    screening = new_screening()
    screening.request_human(now=NOW + MINUTE)
    return screening


def erased_after_qualifying() -> Screening:
    screening = qualified(after=20 * MINUTE)
    screening.erase_personal_data(now=NOW + 60 * MINUTE)
    return screening


def started_the_day_before() -> Screening:
    screening = Screening.start(ScreeningId(uuid4()), now=NOW - timedelta(days=1))
    screening.give_consent(now=NOW - timedelta(days=1))
    for answer in all_answers():
        screening.record_answer(answer, now=NOW - timedelta(days=1))
    screening.confirm_recap(now=NOW - timedelta(days=1))
    return screening


@pytest.fixture
async def week(sessions: Sessions, engine: AsyncEngine) -> None:
    screenings = [
        qualified(after=30 * MINUTE),
        nudged_then_qualified(),
        answered(name, lambda: licence(held=False), after=5 * MINUTE),
        answered(name, licence, lisbon, after=10 * MINUTE),
        abandoned_at_availability(),
        declined_consent(),
        escalated(),
        answered(name),  # still in progress
        erased_after_qualifying(),
        started_the_day_before(),
    ]
    repository = SqlScreeningRepository(sessions)
    for screening in screenings:
        await repository.add(screening)


TODAY = StatsPeriod(started_from=NOW.date(), started_to=NOW.date())


@pytest.mark.usefixtures("week")
async def test_the_counts(sessions: Sessions, engine: AsyncEngine) -> None:
    counts = await SqlScreeningStatsReadModel(sessions).counts(TODAY)
    assert counts.started == 9
    assert counts.outcomes == {Q: 3, D: 2, A: 1, OPT: 1, E: 1}
    assert counts.ended_at_stage == {(A, Stage.AVAILABILITY): 1, (OPT, Stage.CONSENT): 1}
    assert counts.disqualification_reasons == {
        DisqualificationReason.NO_LICENCE: 1,
        DisqualificationReason.OUTSIDE_SERVICE_AREA: 1,
    }
    assert counts.escalation_reasons == {EscalationReason.REQUESTED_HUMAN: 1}
    assert counts.outcomes_by_city == {
        "Madrid": {Q: 2, A: 1},
        "Lisboa": {D: 1},
        None: {D: 1, OPT: 1, E: 1, None: 1, Q: 1},  # no city given, or erased
    }
    assert sorted(counts.decision_seconds) == [s * 60 for s in (5, 10, 20, 30, 120)]
    assert (counts.nudged, counts.nudged_then_decided) == (2, 1)


@pytest.mark.usefixtures("week")
@pytest.mark.parametrize(
    ("period", "started"),
    [
        (StatsPeriod(), 10),
        (StatsPeriod(started_to=(NOW - timedelta(days=1)).date()), 1),
        (StatsPeriod(started_from=(NOW + timedelta(days=1)).date()), 0),
    ],
)
async def test_the_period_is_by_start_day(
    sessions: Sessions, engine: AsyncEngine, period: StatsPeriod, started: int
) -> None:
    assert (await SqlScreeningStatsReadModel(sessions).counts(period)).started == started


@pytest.mark.usefixtures("week")
def test_the_analytics_route(sessions: Sessions, engine: AsyncEngine) -> None:
    app = FastAPI()
    app.include_router(analytics_router, prefix="/api")
    app.state.screening_stats = GetScreeningStats(stats=SqlScreeningStatsReadModel(sessions))
    with TestClient(app) as client:
        response = client.get(
            "/api/analytics/screenings",
            params={"startedFrom": NOW.date().isoformat(), "startedTo": NOW.date().isoformat()},
        )
        assert response.status_code == 200, response.text
        stats = response.json()
        assert (
            client.get(
                "/api/analytics/screenings?startedFrom=2026-12-09&startedTo=2026-12-01"
            ).status_code
            == 422
        )

    assert (stats["started"], stats["inProgress"]) == (9, 1)
    assert stats["completionRate"] == 5 / 8
    assert stats["qualificationRate"] == 3 / 5
    assert stats["nudgeRecoveryRate"] == 1 / 2
    assert stats["timeToDecision"]["medianMinutes"] == 20
    assert stats["byCity"][0] == {"city": "Madrid", "started": 3, "qualified": 2, "disqualified": 0}
    assert stats["byCity"][-1]["city"] is None
    assert {"stage": "availability", "abandoned": 1, "optedOut": 0} in stats["dropOff"]


def test_unwired_analytics_answers_503() -> None:
    app = FastAPI()
    app.include_router(analytics_router)
    with TestClient(app) as client:
        assert client.get("/analytics/screenings").status_code == 503
