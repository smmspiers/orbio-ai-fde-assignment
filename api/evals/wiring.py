"""One conversation's world: the production wiring on its own SQLite database and clock.

The agent is built exactly as ``bootstrap`` builds it (``screening_on``,
``build_llm_adapters``), with two changes for evals: each agent's model is metered, and the clock
is controlled, so "goes silent for three days" runs through the real nudge sweep in no time.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from pydantic_ai.models import Model
from sqlmodel import SQLModel

import sazon.recruitment.adapters.outbound.persistence.tables
import sazon.screening.adapters.outbound.persistence.tables  # noqa: F401 - registers the tables
from evals.metering import Meter, MeteredModel
from sazon.bootstrap import ReferenceData, screening_on
from sazon.platform.db import make_engine, make_sessions
from sazon.platform.settings import Settings
from sazon.screening.adapters.inbound.http import ScreeningUseCases
from sazon.screening.adapters.outbound.llm.models import AgentRole, build_llm_adapters
from sazon.screening.adapters.outbound.persistence.repository import SqlScreeningRepository
from sazon.screening.application.use_cases.send_due_nudges import SendDueNudges
from sazon.screening.domain.screening import Screening
from sazon.shared_kernel.ids import ScreeningId

# Monday 14 December 2026, 10:00 in Madrid: daytime in Spain, so nudges aren't held back by
# quiet hours in the Spanish scenarios.
EVAL_START = datetime(2026, 12, 14, 9, 0, tzinfo=UTC)


class EvalClock:
    def __init__(self, start: datetime = EVAL_START) -> None:
        self.current = start

    def now(self) -> datetime:
        return self.current

    def advance(self, by: timedelta) -> None:
        self.current += by


@dataclass
class RecordingMessenger:
    sent: list[tuple[ScreeningId, str]] = field(default_factory=list)

    async def send(self, screening_id: ScreeningId, text: str) -> None:
        self.sent.append((screening_id, text))


@dataclass
class EvalChat:
    """The agent under test, and handles to inspect what it did."""

    use_cases: ScreeningUseCases
    nudges: SendDueNudges
    messenger: RecordingMessenger
    clock: EvalClock
    meters: dict[AgentRole, Meter]
    _screenings: SqlScreeningRepository

    async def screening(self, screening_id: ScreeningId) -> Screening:
        return await self._screenings.get(screening_id)


async def build_chat(model: str, directory: Path, *, data: ReferenceData | None = None) -> EvalChat:
    settings = Settings(llm_model=model, llm_fallback_model=None)
    engine = make_engine(f"sqlite:///{directory / 'eval.sqlite'}")
    async with engine.begin() as connection:
        await connection.run_sync(SQLModel.metadata.create_all)
    sessions = make_sessions(engine)
    clock = EvalClock()
    meters: dict[AgentRole, Meter] = {}

    def metered(role: AgentRole, built: Model) -> Model:
        meters[role] = Meter()
        return MeteredModel(built, meters[role])

    data = data or ReferenceData.load(settings)
    messenger = RecordingMessenger()
    screenings = SqlScreeningRepository(sessions)
    return EvalChat(
        use_cases=screening_on(sessions, data, build_llm_adapters(settings, wrap=metered), clock),
        nudges=SendDueNudges(
            screenings=screenings,
            clock=clock,
            directory=data.directory,
            templates=data.templates,
            messenger=messenger,
        ),
        messenger=messenger,
        clock=clock,
        meters=meters,
        _screenings=screenings,
    )
