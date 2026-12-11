"""Views for the Screening queries: the applicant's conversation, and analytics (the raw counts
the read model returns, and the stats built on them).

Analytics is counting, not a bounded context (architecture.md §3.2): no aggregates, no rules. The
read model does the ``GROUP BY``s; ``GetScreeningStats`` turns the counts into rates and a funnel.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from sazon.screening.domain.criteria import Stage
from sazon.screening.domain.outcome import DisqualificationReason, EscalationReason, OutcomeKind
from sazon.screening.domain.screening import Role
from sazon.screening.domain.values import Country
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language

# ── the applicant's conversation ─────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationMessage:
    role: Role
    text: str
    sent_at: datetime


@dataclass(frozen=True, slots=True, kw_only=True)
class ConversationView:
    """What the applicant's chat shows: the messages so far (nudges included) and where the
    screening stands. Empty once the applicant's data is erased."""

    screening_id: ScreeningId
    stage: Stage
    outcome: OutcomeKind | None
    language: Language
    country: Country | None  # Spain or Mexico, when known or guessed
    messages: Sequence[ConversationMessage]


# ── analytics ────────────────────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class StatsPeriod:
    """Screenings *started* in this period (UTC days, both ends inclusive); None: unbounded."""

    started_from: date | None = None
    started_to: date | None = None

    def __post_init__(self) -> None:
        if self.started_from and self.started_to and self.started_from > self.started_to:
            msg = "the period ends before it starts"
            raise ValueError(msg)


# ── what the read model returns ──────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class ScreeningCounts:
    started: int
    outcomes: Mapping[OutcomeKind, int]  # ended screenings only; missing kinds: 0
    ended_at_stage: Mapping[tuple[OutcomeKind, Stage], int]
    disqualification_reasons: Mapping[DisqualificationReason, int]
    escalation_reasons: Mapping[EscalationReason, int]
    # city (None: not given, or erased) → outcome (None: still in progress) → screenings
    outcomes_by_city: Mapping[str | None, Mapping[OutcomeKind | None, int]]
    decision_seconds: Sequence[float]  # start → qualified/disqualified, one per screening
    nudged: int  # screenings that got at least one nudge
    nudged_then_decided: int  # … and still reached qualified/disqualified


# ── what the query service returns ───────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class StageDropOff:
    """Screenings that stopped at this stage: went quiet, or opted out."""

    stage: Stage
    abandoned: int
    opted_out: int


@dataclass(frozen=True, slots=True)
class CityOutcomes:
    city: str | None  # None: no city given, or erased
    started: int
    qualified: int
    disqualified: int


@dataclass(frozen=True, slots=True)
class DurationStats:
    """Minutes from the greeting to a decision (qualified or disqualified)."""

    median_minutes: float
    p90_minutes: float


@dataclass(frozen=True, slots=True, kw_only=True)
class ScreeningStatsView:
    period: StatsPeriod
    started: int
    in_progress: int
    outcomes: Mapping[OutcomeKind, int]
    completion_rate: float | None  # decided / ended: None until something has ended
    qualification_rate: float | None  # qualified / decided
    drop_off: Sequence[StageDropOff]  # every stage, in screening order
    disqualification_reasons: Mapping[DisqualificationReason, int]
    escalation_reasons: Mapping[EscalationReason, int]
    by_city: Sequence[CityOutcomes]  # most screenings first
    time_to_decision: DurationStats | None  # None until something has been decided
    nudged: int
    nudge_recovery_rate: float | None  # nudged screenings that still reached a decision
