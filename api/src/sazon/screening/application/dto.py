"""Data crossing the application boundary: requests, results, and the two LLM calls' contexts.

Each turn is extract → apply → reply. The extractor returns an ``Extraction``: plain data,
including proposals for answers. The use case applies it to the aggregate (a proposal that can't
become a valid value becomes a clarification), then the reply writer gets a ``ReplyContext``
describing what the code decided.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import ClassVar

from sazon.screening.domain.criteria import Criterion, Stage
from sazon.screening.domain.flow import NextAction, next_action
from sazon.screening.domain.outcome import Outcome, OutcomeKind
from sazon.screening.domain.screening import AnswerResult, Message, Screening, Warned
from sazon.screening.domain.values import (
    Answer,
    Availability,
    AvailabilityOption,
    Confidence,
    Country,
    DeliveryExperience,
    FullName,
    Location,
    SchedulePreference,
    Shift,
    StartDate,
)
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language

# ── requests and results (inbound) ─────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class StartScreeningRequest:
    language: Language = Language.SPANISH
    country: Country | None = None  # a guess (the ad's country, the browser's locale)


@dataclass(frozen=True, slots=True)
class ApplicantMessage:
    screening_id: ScreeningId
    text: str
    spoken: bool = False  # transcribed from a voice message, so words may be misheard


@dataclass(frozen=True, slots=True)
class SpokenMessage:
    """A voice message: a mono 16-bit PCM WAV (the web chat records it at 16 kHz)."""

    screening_id: ScreeningId
    wav: bytes


@dataclass(frozen=True, slots=True)
class Voice:
    """Who Sofía sounds like: Spanish from Spain or Mexico (by the applicant's location), or
    English."""

    language: Language
    country: Country | None = None


@dataclass(frozen=True, slots=True)
class SpeechRequest:
    """One of the agent's messages, by its position in the transcript."""

    screening_id: ScreeningId
    position: int


@dataclass(frozen=True, slots=True)
class AgentReplyResult:
    """What the applicant sees after a turn, plus where the screening now stands."""

    screening_id: ScreeningId
    reply: str
    stage: Stage
    outcome: OutcomeKind | None
    erased: bool = False  # the applicant confirmed erasure: nothing of theirs is kept


@dataclass(frozen=True, slots=True)
class SpokenReplyResult:
    """A voice turn: what we heard (shown to the applicant, so they can correct it), and the
    agent's reply."""

    transcript: str
    turn: AgentReplyResult


@dataclass(frozen=True, slots=True)
class NudgeReport:
    nudged: int = 0
    abandoned: int = 0
    skipped: int = 0  # changed concurrently (e.g. the applicant just replied)
    failed: int = 0


# ── proposals: what the LLM extracted from the applicant's words ───────────────────────────


@dataclass(frozen=True, slots=True)
class NameProposal:
    criterion: ClassVar[Criterion] = Criterion.FULL_NAME
    full_name: str


@dataclass(frozen=True, slots=True)
class LicenceProposal:
    criterion: ClassVar[Criterion] = Criterion.DRIVERS_LICENCE
    held: bool


@dataclass(frozen=True, slots=True)
class LocationProposal:
    criterion: ClassVar[Criterion] = Criterion.LOCATION
    place: str  # as the applicant said it; resolved by the ServiceAreaDirectory


@dataclass(frozen=True, slots=True)
class AvailabilityProposal:
    criterion: ClassVar[Criterion] = Criterion.AVAILABILITY
    options: frozenset[AvailabilityOption]


@dataclass(frozen=True, slots=True)
class ScheduleProposal:
    criterion: ClassVar[Criterion] = Criterion.SCHEDULE
    shifts: frozenset[Shift]


@dataclass(frozen=True, slots=True)
class ExperienceProposal:
    criterion: ClassVar[Criterion] = Criterion.EXPERIENCE
    years: float
    platforms: tuple[str, ...] | None = None  # None: apps not mentioned


@dataclass(frozen=True, slots=True)
class PlatformsProposal:
    """The delivery apps, in answer to the follow-up question; () for none."""

    platforms: tuple[str, ...]
    raw_quote: str


@dataclass(frozen=True, slots=True)
class StartDateProposal:
    criterion: ClassVar[Criterion] = Criterion.START_DATE
    on: date  # already resolved from "en dos semanas" by the adapter, against today


type Proposal = (
    NameProposal
    | LicenceProposal
    | LocationProposal
    | AvailabilityProposal
    | ScheduleProposal
    | ExperienceProposal
    | StartDateProposal
)


@dataclass(frozen=True, slots=True)
class ProposedAnswer:
    proposal: Proposal
    raw_quote: str  # the applicant's exact words, kept for the recruiter
    confidence: Confidence = Confidence.HIGH


# ── extract: LLM call 1 ────────────────────────────────────────────────────────────────────

RECENT_MESSAGES = 12


@dataclass(frozen=True, slots=True, kw_only=True)
class ExtractionContext:
    """What the extractor needs to read the latest message. Read-only; it changes nothing."""

    screening_id: ScreeningId
    applicant_message: str
    next_action: NextAction  # what was just asked: a bare "sí" means consent or confirmation
    answers: Mapping[Criterion, Answer]
    recent_messages: tuple[Message, ...]
    language: Language
    today: date  # to resolve "en dos semanas" to a date
    spoken: bool = False  # a transcript of speech: names may be misheard

    @classmethod
    def of(
        cls, screening: Screening, applicant_message: str, *, today: date, spoken: bool = False
    ) -> ExtractionContext:
        return cls(
            screening_id=screening.id,
            applicant_message=applicant_message,
            next_action=next_action(screening),
            answers=dict(screening.answers),
            recent_messages=tuple(screening.transcript[-RECENT_MESSAGES:]),
            language=screening.language,
            today=today,
            spoken=spoken,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class Extraction:
    """What the applicant's message says, as data. The use case decides what to do with it."""

    written_in: Language | None  # None: mixed, or too short to tell
    asks_for_language: Language | None = None  # "¿podemos seguir en inglés?"
    gives_consent: bool | None = None  # True accepts, False declines, None: not about consent
    answers: tuple[ProposedAnswer, ...] = ()
    platforms: PlatformsProposal | None = None  # answers the follow-up to experience
    not_understood: tuple[Criterion, ...] = ()  # answered, but nothing usable could be read
    confirms_recap: bool = False
    question: str | None = None  # for the FAQ
    wants_human: bool = False
    wants_to_stop: bool = False
    wants_data_deleted: bool = False  # asked first, then confirmed with a keyword
    abusive: bool = False


# ── reply: LLM call 2 ──────────────────────────────────────────────────────────────────────

type Effect = AnswerResult | Outcome | Warned


@dataclass(frozen=True, slots=True, kw_only=True)
class ReplyContext:
    """What the code decided this turn, for the reply writer to put into words."""

    screening_id: ScreeningId
    effects: tuple[Effect, ...]  # what happened, in order: accepted, clarify, disqualified…
    next_action: NextAction  # what to ask next (or how the screening closed)
    answers: Mapping[Criterion, Answer]  # for the recap
    question: str | None  # the applicant's question, if any
    faq_answer: str | None  # None with a question: say it's passed to the recruiter
    recent_messages: tuple[Message, ...]
    language: Language
    country: Country | None = None  # which Spanish to write: Spain's or Mexico's
    spoken: bool = False  # their message was a voice message: names may be misspelled

    @classmethod
    def of(
        cls,
        screening: Screening,
        effects: tuple[Effect, ...],
        *,
        question: str | None = None,
        faq_answer: str | None = None,
        spoken: bool = False,
    ) -> ReplyContext:
        return cls(
            screening_id=screening.id,
            effects=effects,
            next_action=next_action(screening),
            answers=dict(screening.answers),
            question=question,
            faq_answer=faq_answer,
            recent_messages=tuple(screening.transcript[-RECENT_MESSAGES:]),
            language=screening.language,
            country=screening.country,
            spoken=spoken,
        )


# ── to Recruitment (through the CandidatePipeline port) ───────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class QualifiedApplicant:
    """Everything Recruitment needs, as plain data: Screening's domain types don't leak out."""

    screening_id: ScreeningId
    qualified_at: datetime
    language: Language
    full_name: str
    city: str
    country: str | None
    zone: str | None
    availability: tuple[str, ...]
    shifts: tuple[str, ...]
    years_experience: float
    platforms: tuple[str, ...]
    start_date: date
    raw_quotes: Mapping[str, str] = field(default_factory=dict)
    low_confidence: tuple[str, ...] = ()
    summary: str | None = None

    @classmethod
    def of(cls, screening: Screening, summary: str | None) -> QualifiedApplicant:
        if screening.outcome is None or screening.outcome.kind is not OutcomeKind.QUALIFIED:
            msg = "only a qualified screening can become a candidate"
            raise ValueError(msg)
        values = {a.criterion: a.value for a in screening.answers.values()}
        name, location = values[Criterion.FULL_NAME], values[Criterion.LOCATION]
        availability, schedule = values[Criterion.AVAILABILITY], values[Criterion.SCHEDULE]
        experience, start = values[Criterion.EXPERIENCE], values[Criterion.START_DATE]
        assert isinstance(name, FullName)
        assert isinstance(location, Location)
        assert isinstance(availability, Availability)
        assert isinstance(schedule, SchedulePreference)
        assert isinstance(experience, DeliveryExperience)
        assert isinstance(start, StartDate)
        return cls(
            screening_id=screening.id,
            qualified_at=screening.outcome.decided_at,
            language=screening.language,
            full_name=name.value,
            city=location.city,
            country=location.country,
            zone=location.zone,
            availability=tuple(sorted(availability.options)),
            shifts=tuple(sorted(schedule.shifts)),
            years_experience=experience.years,
            platforms=experience.platforms or (),
            start_date=start.value,
            raw_quotes={c.value: a.raw_quote for c, a in screening.answers.items()},
            low_confidence=tuple(
                c.value for c, a in screening.answers.items() if a.confidence is Confidence.LOW
            ),
            summary=summary,
        )
