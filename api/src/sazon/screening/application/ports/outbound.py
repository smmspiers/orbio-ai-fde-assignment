"""Outbound ports: what the Screening application needs from the outside world.

Adapters implement these Protocols structurally; nothing here knows about SQLModel, PydanticAI or
YAML. Fakes for every port live in ``tests/support`` so use cases are tested without I/O.
"""

from collections.abc import Sequence
from datetime import datetime, tzinfo
from types import TracebackType
from typing import Protocol, Self

from sazon.screening.application.dto import (
    Extraction,
    ExtractionContext,
    QualifiedApplicant,
    ReplyContext,
    Voice,
)
from sazon.screening.application.queries.views import (
    ConversationView,
    ScreeningCounts,
    StatsPeriod,
)
from sazon.screening.domain.screening import Screening
from sazon.screening.domain.values import Country, Location
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language

# ── persistence ────────────────────────────────────────────────────────────────────────────


class ScreeningRepository(Protocol):
    """Each call is its own transaction; inside an open ``UnitOfWork`` it joins that one."""

    async def get(self, screening_id: ScreeningId) -> Screening:
        """Raises ``ScreeningNotFound``."""
        ...

    async def add(self, screening: Screening) -> None: ...

    async def save(self, screening: Screening) -> None:
        """Raises ``ConcurrentUpdate`` if the stored version moved on; bumps ``version``."""
        ...

    async def awaiting_reply(self, silent_since: datetime) -> Sequence[ScreeningId]:
        """Open screenings where the agent spoke last and the applicant has been quiet since
        ``silent_since`` or earlier: the candidates for a nudge or abandonment."""
        ...


class CandidatePipeline(Protocol):
    """Hands screenings over to Recruitment. Inside an open ``UnitOfWork``, its writes join
    that transaction."""

    async def submit(self, applicant: QualifiedApplicant) -> None: ...

    async def erase(self, screening_id: ScreeningId) -> None: ...


class UnitOfWork(Protocol):
    """One transaction across a screening and its candidate: ``async with uow:`` begins it, and the
    repository and pipeline calls made inside join it; leaving without ``commit()`` rolls back.

    Only for the two writes that span both aggregates, so a qualified applicant can never miss
    the recruiters' queue and an erasure can never be half done (architecture.md §3.5a): qualifying
    (save the screening, create the candidate) and erasure (both). Everything else changes one
    screening, and the repository's own transaction is enough.
    """

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

    async def commit(self) -> None: ...


# ── the LLM: extract (call 1) and reply (call 2) ───────────────────────────────────────────


class MessageExtractor(Protocol):
    """Reads the applicant's message into data. Never changes state; the use case applies it."""

    async def extract(self, context: ExtractionContext) -> Extraction:
        """Raises ``AgentUnavailable``."""
        ...


class ReplyWriter(Protocol):
    """Puts what the code decided this turn into a short chat message."""

    async def write(self, context: ReplyContext) -> str:
        """Raises ``AgentUnavailable``."""
        ...


class ScreeningSummariser(Protocol):
    async def summarise(self, screening: Screening) -> str:
        """A short recruiter-facing summary. Raises ``AgentUnavailable``."""
        ...


# ── reference data and content ─────────────────────────────────────────────────────────────


class ServiceAreaDirectory(Protocol):
    def resolve(self, place: str) -> Location | None:
        """Match free text ("CDMX", "Vallecas") to a location, served or not. None if unknown."""
        ...

    def timezone_of(self, location: Location | None, country: Country | None = None) -> tzinfo:
        """The applicant's time zone, for quiet hours: their city's; else their country's (the
        guess made when the chat started, before they say where they are); else a default."""
        ...


class KnowledgeBase(Protocol):
    def answer(self, question: str) -> str | None:
        """An approved FAQ answer, or None (the agent then passes the question on)."""
        ...


class MessageTemplates(Protocol):
    """Fixed wording, not generated: the greeting carries the AI disclosure and the consent
    request, and WhatsApp needs pre-approved templates for nudges outside the 24 h window."""

    def greeting(self, language: Language) -> str: ...

    def nudge(self, number: int, language: Language) -> str: ...

    def agent_unavailable(self, language: Language) -> str:
        """Asks the applicant to send that again: a failed turn keeps only their message."""
        ...

    def erasure_check(self, language: Language) -> str:
        """Asks an applicant who wants their data deleted to confirm with a keyword."""
        ...

    def erased(self, language: Language) -> str:
        """Says their data has been deleted. Sent, never stored: nothing of theirs is kept."""
        ...


# ── delivery and infrastructure ────────────────────────────────────────────────────────────


class ApplicantMessenger(Protocol):
    """Pushes a message the applicant didn't prompt (a nudge). On the web chat this is a no-op:
    the transcript is the delivery. On WhatsApp it calls the Business API."""

    async def send(self, screening_id: ScreeningId, text: str) -> None: ...


class Clock(Protocol):
    def now(self) -> datetime:
        """Timezone-aware UTC."""
        ...


class IdGenerator(Protocol):
    def new_screening_id(self) -> ScreeningId: ...


# ── read models: the read side's ports, one per query service ────────────────────────────────


class ConversationReadModel(Protocol):
    async def find(self, screening_id: ScreeningId) -> ConversationView | None:
        """None when there's no such screening."""
        ...


class ScreeningStatsReadModel(Protocol):
    async def counts(self, period: StatsPeriod) -> ScreeningCounts:
        """Counts over screenings started in ``period``, erased ones included: erasure keeps
        the outcome, stage and timings, which identify no one."""
        ...


# ── speech ─────────────────────────────────────────────────────────────────────────────────


class SpeechToText(Protocol):
    async def transcribe(self, wav: bytes) -> str:
        """The words in a mono 16-bit WAV (8 to 48 kHz), punctuated; "" for silence. Raises
        ``UnreadableAudio`` for any other format, or a recording that's too long."""
        ...


class TextToSpeech(Protocol):
    async def speak(self, text: str, voice: Voice) -> bytes:
        """The text read aloud, as a WAV."""
        ...
