"""ScreeningFlow: the state machine. Decides what the agent does next; the LLM only words it.

The LLM is told this action every turn and cannot change it. Because applicants may answer
several things at once, the next question is always the first criterion still missing.
"""

from dataclasses import dataclass

from sazon.screening.domain.criteria import ClarificationReason, Criterion
from sazon.screening.domain.outcome import Outcome
from sazon.screening.domain.screening import Screening


@dataclass(frozen=True, slots=True)
class AskConsent:
    pass


@dataclass(frozen=True, slots=True)
class Ask:
    criterion: Criterion


@dataclass(frozen=True, slots=True)
class AskPlatforms:
    """The follow-up to experience: which delivery apps. One question per message, so the
    years and the apps are asked separately."""


@dataclass(frozen=True, slots=True)
class Clarify:
    criterion: Criterion
    reason: ClarificationReason


@dataclass(frozen=True, slots=True)
class ConfirmRecap:
    pass


@dataclass(frozen=True, slots=True)
class Close:
    outcome: Outcome


type NextAction = AskConsent | Ask | AskPlatforms | Clarify | ConfirmRecap | Close


def next_action(screening: Screening) -> NextAction:
    if screening.outcome is not None:
        return Close(screening.outcome)
    if not screening.has_consent:
        return AskConsent()
    if (pending := screening.pending_clarification) is not None:
        return Clarify(pending.criterion, pending.reason)
    if screening.asks_platforms_next:
        return AskPlatforms()
    if missing := screening.missing_criteria:
        return Ask(missing[0])
    return ConfirmRecap()
