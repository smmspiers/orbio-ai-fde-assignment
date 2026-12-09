"""How a screening ended, why, and at which stage (the stage gives drop-off analytics)."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from sazon.screening.domain.criteria import Stage


class OutcomeKind(StrEnum):
    QUALIFIED = "qualified"
    DISQUALIFIED = "disqualified"
    ABANDONED = "abandoned"
    ESCALATED = "escalated"
    OPTED_OUT = "opted_out"  # includes declining consent (stage = CONSENT)


class DisqualificationReason(StrEnum):
    NO_LICENCE = "no_licence"
    OUTSIDE_SERVICE_AREA = "outside_service_area"


class EscalationReason(StrEnum):
    REQUESTED_HUMAN = "requested_human"
    REPEATED_CONFUSION = "repeated_confusion"
    ABUSE = "abuse"


@dataclass(frozen=True, slots=True, kw_only=True)
class Outcome:
    kind: OutcomeKind
    stage: Stage
    decided_at: datetime
    disqualification_reason: DisqualificationReason | None = None
    escalation_reason: EscalationReason | None = None

    def __post_init__(self) -> None:
        if (self.kind is OutcomeKind.DISQUALIFIED) != (self.disqualification_reason is not None):
            msg = "a disqualification reason is required exactly when disqualified"
            raise ValueError(msg)
        if (self.kind is OutcomeKind.ESCALATED) != (self.escalation_reason is not None):
            msg = "an escalation reason is required exactly when escalated"
            raise ValueError(msg)
