"""In-memory fakes for every Screening outbound port. Use cases are tested against these."""

import copy
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, tzinfo
from types import TracebackType
from typing import Self
from uuid import UUID
from zoneinfo import ZoneInfo

from sazon.screening.application.dto import (
    Extraction,
    ExtractionContext,
    QualifiedApplicant,
    ReplyContext,
    Voice,
)
from sazon.screening.application.errors import (
    AgentUnavailable,
    ConcurrentUpdate,
    ScreeningNotFound,
)
from sazon.screening.application.queries.views import ConversationMessage, ConversationView
from sazon.screening.domain.screening import Role, Screening
from sazon.screening.domain.values import Country, Location
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language


class FixedClock:
    def __init__(self, now: datetime) -> None:
        self.current = now

    def now(self) -> datetime:
        return self.current

    def advance(self, delta: timedelta) -> None:
        self.current += delta


class SequentialIds:
    def __init__(self) -> None:
        self._next = 0

    def new_screening_id(self) -> ScreeningId:
        self._next += 1
        return ScreeningId(UUID(int=self._next))


@dataclass
class Store:
    """What's committed: the fake database."""

    screenings: dict[ScreeningId, Screening] = field(default_factory=dict)
    candidates: dict[ScreeningId, QualifiedApplicant] = field(default_factory=dict)
    commits: int = 0


class InMemoryScreenings:
    """Writes go straight to the store, like a repository whose every call commits. Inside a
    ``FakeUnitOfWork`` they are undone unless it commits."""

    def __init__(self, store: Store) -> None:
        self._store = store

    async def get(self, screening_id: ScreeningId) -> Screening:
        found = self._store.screenings.get(screening_id)
        if found is None:
            raise ScreeningNotFound(screening_id)
        return copy.deepcopy(found)  # callers get their own copy, like rows loaded from a DB

    async def add(self, screening: Screening) -> None:
        self._store.screenings[screening.id] = copy.deepcopy(screening)

    async def save(self, screening: Screening) -> None:
        stored = self._store.screenings[screening.id]
        if stored.version != screening.version:
            raise ConcurrentUpdate(screening.id)
        screening.version += 1
        self._store.screenings[screening.id] = copy.deepcopy(screening)

    async def awaiting_reply(self, silent_since: datetime) -> Sequence[ScreeningId]:
        def waiting(s: Screening) -> bool:
            last = s.last_message
            quiet_since = s.last_applicant_message_at or s.started_at
            return (
                s.is_open
                and last is not None
                and last.role is Role.AGENT
                and quiet_since <= silent_since
            )

        return [s.id for s in self._store.screenings.values() if waiting(s)]


class InMemoryPipeline:
    """Hands qualified applicants to the store's ``candidates``, like Recruitment would."""

    def __init__(self, store: Store) -> None:
        self._store = store

    async def submit(self, applicant: QualifiedApplicant) -> None:
        self._store.candidates[applicant.screening_id] = applicant

    async def erase(self, screening_id: ScreeningId) -> None:
        self._store.candidates.pop(screening_id, None)


class FakeUnitOfWork:
    """One transaction over the store: what's written inside ``async with uow:`` is undone on
    the way out unless ``commit()`` was called."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self._snapshot: tuple[dict[ScreeningId, Screening], dict[ScreeningId, QualifiedApplicant]]
        self._snapshot = ({}, {})
        self._committed = False

    async def __aenter__(self) -> Self:
        self._snapshot = copy.deepcopy((self.store.screenings, self.store.candidates))
        self._committed = False
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if not self._committed:
            screenings, candidates = self._snapshot
            self.store.screenings.clear()
            self.store.screenings.update(screenings)
            self.store.candidates.clear()
            self.store.candidates.update(candidates)

    async def commit(self) -> None:
        self._committed = True
        self.store.commits += 1


COUNTRY_TIMEZONES = {
    Country.SPAIN: ZoneInfo("Europe/Madrid"),
    Country.MEXICO: ZoneInfo("America/Mexico_City"),
}


class FakeDirectory:
    def __init__(self, places: dict[str, Location] | None = None) -> None:
        self.places = places or {}

    def resolve(self, place: str) -> Location | None:
        return self.places.get(place.lower())

    def timezone_of(self, location: Location | None, country: Country | None = None) -> tzinfo:
        """UTC, unless only the country is known: then a real one, to test quiet hours by it."""
        if location is None and country is not None:
            return COUNTRY_TIMEZONES[country]
        return UTC


class FakeKnowledge:
    def __init__(self, faq: dict[str, str] | None = None) -> None:
        self.faq = faq or {}

    def answer(self, question: str) -> str | None:
        return self.faq.get(question)


class FakeTemplates:
    def greeting(self, language: Language) -> str:
        return f"greeting[{language}]"

    def nudge(self, number: int, language: Language) -> str:
        return f"nudge {number}[{language}]"

    def agent_unavailable(self, language: Language) -> str:
        return f"unavailable[{language}]"

    def erasure_check(self, language: Language) -> str:
        return f"reply BORRAR or DELETE to erase[{language}]"

    def erased(self, language: Language) -> str:
        return f"erased[{language}]"


class RecordingMessenger:
    def __init__(self) -> None:
        self.sent: list[tuple[ScreeningId, str]] = []
        self.unreachable: set[ScreeningId] = set()

    async def send(self, screening_id: ScreeningId, text: str) -> None:
        if screening_id in self.unreachable:
            msg = "delivery failed"
            raise ConnectionError(msg)
        self.sent.append((screening_id, text))


class ScriptedExtractor:
    """Plays a test-defined extraction in place of LLM call 1, recording what it was shown."""

    def __init__(self) -> None:
        self.next: Extraction | None = None  # None: behave as if the LLM is down
        self.contexts: list[ExtractionContext] = []

    async def extract(self, context: ExtractionContext) -> Extraction:
        self.contexts.append(context)
        if self.next is None:
            raise AgentUnavailable
        return self.next


class RecordingReplyWriter:
    """Stands in for LLM call 2: describes the next action, so tests can see what it was told."""

    def __init__(self) -> None:
        self.available = True
        self.contexts: list[ReplyContext] = []

    async def write(self, context: ReplyContext) -> str:
        self.contexts.append(context)
        if not self.available:
            raise AgentUnavailable
        if context.faq_answer is not None:
            return context.faq_answer
        return f"reply[{context.language}]: {type(context.next_action).__name__}"


class FakeSummariser:
    def __init__(self, *, available: bool = True) -> None:
        self.available = available

    async def summarise(self, screening: Screening) -> str:
        if not self.available:
            raise AgentUnavailable
        return f"summary of {screening.id}"


class InMemoryConversations:
    """``ConversationReadModel`` over the fake database."""

    def __init__(self, store: Store) -> None:
        self._store = store

    async def find(self, screening_id: ScreeningId) -> ConversationView | None:
        screening = self._store.screenings.get(screening_id)
        if screening is None:
            return None
        return ConversationView(
            screening_id=screening.id,
            stage=screening.current_stage,
            outcome=screening.outcome.kind if screening.outcome else None,
            language=screening.language,
            country=screening.country,
            messages=tuple(
                ConversationMessage(role=m.role, text=m.text, sent_at=m.sent_at)
                for m in screening.transcript
            ),
        )


class FakeSpeechToText:
    """Hears whatever the test says was said; records the audio it was given."""

    def __init__(self, heard: str = "") -> None:
        self.heard = heard
        self.audio: list[bytes] = []

    async def transcribe(self, wav: bytes) -> str:
        self.audio.append(wav)
        return self.heard


class FakeTextToSpeech:
    """'Speaks' by returning the text and voice as bytes, so tests can see what was read."""

    async def speak(self, text: str, voice: Voice) -> bytes:
        return f"{voice.language}/{voice.country}: {text}".encode()
