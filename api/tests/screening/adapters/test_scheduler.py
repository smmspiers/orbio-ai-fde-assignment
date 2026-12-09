"""The nudge sweep: its DBOS schedule, and a real run under DBOS."""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from sazon.main import create_app
from sazon.platform.settings import Settings
from sazon.screening.adapters.inbound import scheduler
from sazon.screening.adapters.outbound.persistence.repository import SqlScreeningRepository
from sazon.screening.application.dto import NudgeReport
from sazon.screening.domain.outcome import OutcomeKind
from sazon.screening.domain.screening import Screening
from sazon.shared_kernel.ids import ScreeningId
from support.database import migrated_sessions


class CountingSweep:
    def __init__(self) -> None:
        self.runs = 0

    async def execute(self) -> NudgeReport:
        self.runs += 1
        return NudgeReport(nudged=1)


def test_the_schedule_runs_the_sweep_workflow() -> None:
    sweep = CountingSweep()
    (schedule,) = scheduler.schedules(sweep, cron="*/5 * * * *")
    assert schedule["schedule_name"] == scheduler.SCHEDULE_NAME
    assert schedule["schedule"] == "*/5 * * * *"
    assert schedule["workflow_fn"] is scheduler.nudge_sweep


async def test_a_silent_applicant_is_abandoned_by_the_scheduled_sweep(tmp_path: Path) -> None:
    """The app runs on TestClient's own event loop; this test reads the database from its own."""
    sessions = migrated_sessions(tmp_path)
    four_days_ago = datetime.now(UTC) - timedelta(days=4)
    screening = Screening.start(ScreeningId(uuid4()), now=four_days_ago)
    screening.reply("¡Hola! ¿Aceptas…?", now=four_days_ago)  # the agent spoke last: we wait
    screenings = SqlScreeningRepository(sessions)
    await screenings.add(screening)

    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'sazon.sqlite'}",
        dbos_system_database_url=f"sqlite:///{tmp_path / 'dbos.sqlite'}",
        nudge_sweep_schedule="* * * * * *",  # every second
    )
    with TestClient(create_app(settings)):  # the lifespan launches DBOS and applies the schedule
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            outcome = (await screenings.get(screening.id)).outcome
            if outcome is not None:
                break
            await asyncio.sleep(0.2)

    assert outcome is not None
    assert outcome.kind is OutcomeKind.ABANDONED
