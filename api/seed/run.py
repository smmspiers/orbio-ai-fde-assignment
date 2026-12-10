"""Drives the demo applicants through the real use cases, then has recruiters work the queue."""

import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from sazon.bootstrap import ReferenceData, candidate_pipeline_on, recruitment_on
from sazon.platform.db import Sessions, SqlUnitOfWork, make_engine, make_sessions
from sazon.platform.settings import Settings
from sazon.recruitment.application.dto import (
    AddNoteRequest,
    HireRequest,
    RejectRequest,
    ScheduleInterviewRequest,
    ShortlistRequest,
)
from sazon.screening.adapters.outbound.persistence.repository import SqlScreeningRepository
from sazon.screening.adapters.outbound.system import Uuid7Ids
from sazon.screening.application.dto import ApplicantMessage, StartScreeningRequest
from sazon.screening.application.use_cases.handle_applicant_message import (
    HandleApplicantMessage,
)
from sazon.screening.application.use_cases.start_screening import StartScreening
from sazon.screening.domain.criteria import Criterion
from sazon.screening.domain.flow import Ask, AskConsent, AskPlatforms, Close, NextAction
from sazon.shared_kernel.ids import CandidateId, ScreeningId
from seed.agent import PlainReplyWriter, PlainSummariser, ScriptedExtractor
from seed.applicants import Applicant, applicants, message

RECRUITERS = {"es": "Laura Gómez", "mx": "Diego Ramírez", "en": "Laura Gómez"}
REJECTIONS = [
    "No se presentó a la entrevista.",
    "Busca solo una semana de trabajo; no encaja con el puesto.",
    "Aceptó otra oferta antes de la entrevista.",
]
NOTES = [
    "Llamada rápida: muy buena actitud, tiene moto propia.",
    "Prefiere zona centro si hay hueco.",
    "Confirmar por teléfono la fecha de inicio.",
    "Ha trabajado con nosotros como extra en verano.",
]


class SeedClock:
    def __init__(self, at: datetime) -> None:
        self.current = at

    def now(self) -> datetime:
        return self.current


class AlreadySeeded(Exception):
    pass


@dataclass
class Report:
    started: int = 0
    candidates: list[CandidateId] = field(default_factory=list)
    decisions: int = 0


async def seed(settings: Settings, *, now: datetime | None = None) -> Report:
    """Adds the demo screenings and candidates to the database ``settings`` points at.

    Raises ``AlreadySeeded`` if it has run against this database before: the applicants are the
    same people every run, so a second run would only add duplicates.
    """
    now = now or datetime.now(UTC)
    people = applicants(now)
    engine = make_engine(settings.database_url)
    try:
        async with engine.connect() as connection:
            found = await connection.execute(
                text("SELECT 1 FROM candidate WHERE full_name = :name LIMIT 1"),
                {"name": next(a for a in people if a.ending == "qualified").full_name},
            )
            if found.first() is not None:
                raise AlreadySeeded
        sessions = make_sessions(engine)
        world = _World.on(sessions, ReferenceData.load(settings), now)
        report = Report()
        for applicant in people:
            screening_id = await world.screen(applicant)
            report.started += 1
            if applicant.ending == "qualified":
                report.candidates.append(CandidateId(screening_id))
        report.decisions = await world.work_the_queue(people, report.candidates, now)
        return report
    finally:
        await engine.dispose()


@dataclass
class _World:
    clock: SeedClock
    sessions: Sessions
    data: ReferenceData
    extractor: ScriptedExtractor
    replies: PlainReplyWriter
    start: StartScreening
    handle: HandleApplicantMessage
    rng: random.Random

    @classmethod
    def on(cls, sessions: Sessions, data: ReferenceData, now: datetime) -> _World:
        """The screening use cases as ``bootstrap.screening_on`` wires them, with the three LLM
        calls swapped for the scripted stand-ins."""
        clock = SeedClock(now)
        screenings = SqlScreeningRepository(sessions)
        extractor = ScriptedExtractor()
        replies = PlainReplyWriter()
        return cls(
            clock=clock,
            sessions=sessions,
            data=data,
            extractor=extractor,
            replies=replies,
            start=StartScreening(
                screenings=screenings, clock=clock, ids=Uuid7Ids(), templates=data.templates
            ),
            handle=HandleApplicantMessage(
                screenings=screenings,
                candidates=candidate_pipeline_on(sessions, clock),
                uow=SqlUnitOfWork(sessions),
                clock=clock,
                extractor=extractor,
                reply_writer=replies,
                summariser=PlainSummariser(replies.applicants),
                directory=data.directory,
                knowledge=data.knowledge,
                templates=data.templates,
            ),
            rng=random.Random(11),
        )

    async def screen(self, a: Applicant) -> ScreeningId:
        """One applicant's conversation, turn by turn, from the greeting to where it ends."""
        self.clock.current = a.started_at
        started = await self.start.execute(StartScreeningRequest(language=a.language))
        screening_id = started.screening_id
        self.replies.applicants[screening_id] = a
        action: NextAction = AskConsent()
        came_back = False
        while not isinstance(action, Close):
            asked = _asked(action)
            if asked is not None and asked == a.stops_at:
                if a.ending == "abandoned":
                    await self._go_quiet(screening_id, nudges=2, abandon=True)
                return screening_id
            if asked is not None and asked == a.nudged_back and not came_back:
                await self._go_quiet(screening_id, nudges=1, abandon=False)
                came_back = True
            self.clock.current += timedelta(seconds=self.rng.randint(15, 100))
            text, extraction = message(a, action)
            self.extractor.queued.append(extraction)
            await self.handle.execute(ApplicantMessage(screening_id, text))
            action = self.replies.next_actions[screening_id]
        return screening_id

    async def _go_quiet(self, screening_id: ScreeningId, *, nudges: int, abandon: bool) -> None:
        """Silence, the re-engagement nudges at 2 h and 24 h, and abandonment at 72 h: the
        steps the nudge sweep takes, for this screening only (the sweep would touch others)."""
        screenings = SqlScreeningRepository(self.sessions)
        went_quiet = self.clock.current
        for number, after in enumerate((timedelta(hours=2), timedelta(hours=24))[:nudges], 1):
            self.clock.current = went_quiet + after + timedelta(minutes=self.rng.randint(1, 20))
            screening = await screenings.get(screening_id)
            text = self.data.templates.nudge(number, screening.language)
            screening.record_nudge(number, text, now=self.clock.current)
            await screenings.save(screening)
        if abandon:
            self.clock.current = went_quiet + timedelta(hours=72, minutes=5)
            screening = await screenings.get(screening_id)
            screening.abandon(now=self.clock.current)
            await screenings.save(screening)
        else:
            self.clock.current += timedelta(minutes=self.rng.randint(5, 90))

    async def work_the_queue(
        self, people: list[Applicant], candidates: list[CandidateId], now: datetime
    ) -> int:
        """Recruiters move the older candidates along: shortlist, interview, hire or reject,
        with a few notes. Each step happens a while after the last, and none after ``now``."""
        recruitment = recruitment_on(self.sessions, self.clock)
        by_id = {CandidateId(sid): a for sid, a in self.replies.applicants.items()}
        decisions = 0
        for candidate_id in candidates:
            a = by_id[candidate_id]
            who = RECRUITERS[a.region]
            at = _working_hours(a.started_at + timedelta(hours=self.rng.randint(3, 30)))
            # The older the candidate, the further along the pipeline they're likely to be.
            weights = [1, 1, 2, 4, 2] if now - a.started_at > timedelta(days=9) else [4, 3, 3, 0, 1]
            goal = self.rng.choices(
                ["new", "shortlisted", "interview", "hired", "rejected"], weights=weights
            )[0]
            if goal == "new" or at >= now:
                continue
            self.clock.current = at
            if self.rng.random() < 0.3:
                await recruitment.add_note.execute(
                    AddNoteRequest(candidate_id, who, self.rng.choice(NOTES))
                )
            if goal == "rejected" and self.rng.random() < 0.5:
                await recruitment.reject.execute(
                    RejectRequest(candidate_id, who, self.rng.choice(REJECTIONS))
                )
                decisions += 1
                continue
            await recruitment.shortlist.execute(ShortlistRequest(candidate_id, who))
            decisions += 1
            if goal == "shortlisted":
                continue
            booked = _working_hours(at + timedelta(hours=self.rng.randint(1, 20)))
            interview = (booked + timedelta(days=self.rng.randint(1, 3))).replace(
                hour=self.rng.choice([9, 11, 15, 17]), minute=0, second=0, microsecond=0
            )
            if booked >= now:
                continue
            self.clock.current = booked
            await recruitment.schedule_interview.execute(
                ScheduleInterviewRequest(candidate_id, who, interview)
            )
            decisions += 1
            after = _working_hours(interview + timedelta(hours=2))
            if goal == "interview" or after >= now:
                continue
            self.clock.current = after
            if goal == "hired":
                await recruitment.hire.execute(HireRequest(candidate_id, who))
            else:
                await recruitment.reject.execute(
                    RejectRequest(candidate_id, who, self.rng.choice(REJECTIONS))
                )
            decisions += 1
        return decisions


def _working_hours(at: datetime) -> datetime:
    """Recruiters act between 9:00 and 19:00 (UTC, near enough for the demo)."""
    if at.hour < 9:
        return at.replace(hour=9)
    if at.hour >= 19:
        return (at + timedelta(days=1)).replace(hour=9)
    return at


def _asked(action: NextAction) -> Criterion | None:
    match action:
        case Ask(criterion=criterion):
            return criterion
        case AskPlatforms():
            return Criterion.EXPERIENCE
        case _:
            return None
