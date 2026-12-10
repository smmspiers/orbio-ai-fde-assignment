"""The demo seed runs end to end on a fresh database, and only once."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlmodel import SQLModel

import sazon.recruitment.adapters.outbound.persistence.tables
import sazon.screening.adapters.outbound.persistence.tables  # noqa: F401 - registers the tables
from sazon.platform.db import make_engine
from sazon.platform.settings import Settings
from seed.applicants import ENDINGS, applicants
from seed.run import AlreadySeeded, seed

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


async def test_the_seed_fills_every_view_of_the_dashboard(tmp_path: Path) -> None:
    settings = Settings(database_url=f"sqlite:///{tmp_path / 'demo.sqlite'}")
    engine = make_engine(settings.database_url)
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)

    report = await seed(settings, now=NOW)

    assert report.started == sum(n for _, n in ENDINGS)
    assert len(report.candidates) == dict(ENDINGS)["qualified"]
    async with engine.connect() as connection:
        outcomes = dict(
            (
                await connection.execute(
                    text(
                        "SELECT coalesce(outcome_kind, 'open'), count(*) FROM screening GROUP BY 1"
                    )
                )
            ).all()
        )
        statuses = {
            row[0] for row in await connection.execute(text("SELECT status FROM candidate"))
        }
        latest = (
            await connection.execute(text("SELECT max(sent_at) FROM screening_message"))
        ).scalar()
    await engine.dispose()

    assert set(outcomes) == {
        "qualified", "disqualified", "abandoned", "opted_out", "escalated", "open",
    }  # fmt: skip
    assert {"new", "shortlisted", "interview"} <= statuses
    assert datetime.fromisoformat(str(latest)).replace(tzinfo=UTC) <= NOW  # nothing in the future
    with pytest.raises(AlreadySeeded):
        await seed(settings, now=NOW)


def test_the_applicants_are_the_same_every_run() -> None:
    assert applicants(NOW) == applicants(NOW)
    assert len({a.full_name for a in applicants(NOW)}) == sum(n for _, n in ENDINGS)
