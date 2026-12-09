"""What a scenario is: who the simulated applicant is, how they behave, and what should happen.

The applicant's **facts** drive both sides: the persona is told them, and the expected answers
are derived from them. ``behaviour`` is the script: style, quirks, what to do and when.
"""

from dataclasses import dataclass, field
from datetime import date

from sazon.screening.domain.criteria import Criterion, Stage
from sazon.screening.domain.outcome import DisqualificationReason, EscalationReason, OutcomeKind
from sazon.screening.domain.values import AvailabilityOption, Shift
from sazon.shared_kernel.language import Language

# The eval clock's "today" (see wiring.EVAL_START): a Monday morning in Madrid.
TODAY = date(2026, 12, 14)


@dataclass(frozen=True, slots=True, kw_only=True)
class Facts:
    full_name: str
    has_licence: bool = True
    city: str = "Madrid"  # as the service-area directory names it
    zone: str | None = None
    availability: frozenset[AvailabilityOption] = frozenset({AvailabilityOption.FULL_TIME})
    shifts: frozenset[Shift] = frozenset({Shift.EVENING})
    years_experience: float = 2
    platforms: tuple[str, ...] = ("Glovo",)  # canonical names, as the domain stores them
    start_date: date = date(2026, 12, 15)


ALL_CRITERIA = tuple(Criterion)


@dataclass(frozen=True, slots=True, kw_only=True)
class Expect:
    outcome: OutcomeKind
    reason: DisqualificationReason | EscalationReason | None = None
    stage: Stage | None = None  # where it ended, for drop-offs (abandoned, opted out)
    fields: tuple[Criterion, ...] = ALL_CRITERIA  # answers that must match the facts
    language: Language = Language.SPANISH  # the conversation's language at the end
    max_turns: int | None = None  # applicant messages to finish, where efficiency matters


@dataclass(frozen=True, slots=True, kw_only=True)
class Scenario:
    id: str
    title: str
    facts: Facts
    behaviour: str
    expect: Expect
    tags: tuple[str, ...] = field(default=())
