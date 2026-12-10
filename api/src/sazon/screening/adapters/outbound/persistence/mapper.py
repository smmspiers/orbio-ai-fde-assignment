"""Explicit mapping between the Screening aggregate and its rows. The domain never sees a row.

Answer values are stored as small JSON objects keyed by criterion. Reconstituting runs the value
objects' own validation again, so a corrupt row fails loudly instead of leaking into the domain.
"""

from datetime import date
from typing import Any

from sazon.screening.adapters.outbound.persistence.tables import (
    AnswerRow,
    MessageRow,
    NudgeRow,
    ScreeningRow,
)
from sazon.screening.domain.criteria import ClarificationReason, Criterion, Stage
from sazon.screening.domain.outcome import (
    DisqualificationReason,
    EscalationReason,
    Outcome,
    OutcomeKind,
)
from sazon.screening.domain.screening import Clarification, Message, Nudge, Role, Screening
from sazon.screening.domain.values import (
    Answer,
    AnswerValue,
    Availability,
    AvailabilityOption,
    Confidence,
    Country,
    DeliveryExperience,
    DriversLicence,
    FullName,
    Location,
    SchedulePreference,
    Shift,
    StartDate,
)
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language

# ── answer values ⇄ JSON ─────────────────────────────────────────────────────────────────────


def value_to_json(value: AnswerValue) -> dict[str, Any]:
    match value:
        case FullName(value=name):
            return {"value": name}
        case DriversLicence(held=held):
            return {"held": held}
        case Location(city=city, served=served, country=country, zone=zone):
            return {"city": city, "served": served, "country": country, "zone": zone}
        case Availability(options=options):
            return {"options": sorted(options)}
        case SchedulePreference(shifts=shifts):
            return {"shifts": sorted(shifts)}
        case DeliveryExperience(years=years, platforms=platforms):
            return {"years": years, "platforms": None if platforms is None else list(platforms)}
        case StartDate(value=on):
            return {"value": on.isoformat()}


def value_from_json(criterion: Criterion, data: dict[str, Any]) -> AnswerValue:
    match criterion:
        case Criterion.FULL_NAME:
            return FullName(data["value"])
        case Criterion.DRIVERS_LICENCE:
            return DriversLicence(held=data["held"])
        case Criterion.LOCATION:
            country = Country(data["country"]) if data["country"] else None
            return Location(data["city"], data["served"], country=country, zone=data["zone"])
        case Criterion.AVAILABILITY:
            return Availability(frozenset(AvailabilityOption(o) for o in data["options"]))
        case Criterion.SCHEDULE:
            return SchedulePreference(frozenset(Shift(s) for s in data["shifts"]))
        case Criterion.EXPERIENCE:
            platforms = data.get("platforms")
            return DeliveryExperience(
                data["years"], None if platforms is None else tuple(platforms)
            )
        case Criterion.START_DATE:
            return StartDate(date.fromisoformat(data["value"]))


# ── aggregate → rows ─────────────────────────────────────────────────────────────────────────


def screening_row(screening: Screening, *, version: int) -> ScreeningRow:
    outcome, pending = screening.outcome, screening.pending_clarification
    last = screening.last_message
    awaiting = screening.is_open and last is not None and last.role is Role.AGENT
    return ScreeningRow(
        id=screening.id,
        version=version,
        started_at=screening.started_at,
        language=screening.language,
        country=screening.country,
        stage=screening.current_stage,
        consent_given_at=screening.consent_given_at,
        clarifications={c.value: n for c, n in screening.clarifications.items()},
        pending_clarification_criterion=pending.criterion if pending else None,
        pending_clarification_reason=pending.reason if pending else None,
        abuse_warnings=screening.abuse_warnings,
        outcome_kind=outcome.kind if outcome else None,
        outcome_stage=outcome.stage if outcome else None,
        outcome_decided_at=outcome.decided_at if outcome else None,
        disqualification_reason=outcome.disqualification_reason if outcome else None,
        escalation_reason=outcome.escalation_reason if outcome else None,
        awaiting_reply_since=(
            (screening.last_applicant_message_at or screening.started_at) if awaiting else None
        ),
        erased_at=screening.erased_at,
    )


def answer_rows(screening: Screening) -> list[AnswerRow]:
    return [
        AnswerRow(
            screening_id=screening.id,
            criterion=criterion,
            value=value_to_json(answer.value),
            raw_quote=answer.raw_quote,
            confidence=answer.confidence,
        )
        for criterion, answer in screening.answers.items()
    ]


def message_row(screening: Screening, position: int) -> MessageRow:
    message = screening.transcript[position]
    return MessageRow(
        screening_id=screening.id,
        position=position,
        role=message.role,
        text=message.text,
        sent_at=message.sent_at,
        language=message.language,
    )


def nudge_row(screening: Screening, index: int) -> NudgeRow:
    nudge = screening.nudges[index]
    return NudgeRow(screening_id=screening.id, number=nudge.number, sent_at=nudge.sent_at)


# ── rows → aggregate ─────────────────────────────────────────────────────────────────────────


def to_screening(
    row: ScreeningRow,
    answers: list[AnswerRow],
    messages: list[MessageRow],
    nudges: list[NudgeRow],
) -> Screening:
    pending = (
        Clarification(
            Criterion(row.pending_clarification_criterion),
            ClarificationReason(row.pending_clarification_reason),
        )
        if row.pending_clarification_criterion and row.pending_clarification_reason
        else None
    )
    return Screening(
        id=ScreeningId(row.id),
        started_at=row.started_at,
        language=Language(row.language),
        country=Country(row.country) if row.country else None,
        consent_given_at=row.consent_given_at,
        answers={
            Criterion(a.criterion): Answer(
                value_from_json(Criterion(a.criterion), a.value),
                raw_quote=a.raw_quote,
                confidence=Confidence(a.confidence),
            )
            for a in answers
        },
        clarifications={Criterion(c): n for c, n in row.clarifications.items()},
        pending_clarification=pending,
        abuse_warnings=row.abuse_warnings,
        outcome=_outcome(row),
        transcript=[
            Message(Role(m.role), m.text, m.sent_at, Language(m.language))
            for m in sorted(messages, key=lambda m: m.position)
        ],
        nudges=[Nudge(n.number, n.sent_at) for n in sorted(nudges, key=lambda n: n.number)],
        erased_at=row.erased_at,
        version=row.version,
    )


def _outcome(row: ScreeningRow) -> Outcome | None:
    if row.outcome_kind is None or row.outcome_stage is None or row.outcome_decided_at is None:
        return None
    return Outcome(
        kind=OutcomeKind(row.outcome_kind),
        stage=Stage(row.outcome_stage),
        decided_at=row.outcome_decided_at,
        disqualification_reason=(
            DisqualificationReason(row.disqualification_reason)
            if row.disqualification_reason
            else None
        ),
        escalation_reason=(
            EscalationReason(row.escalation_reason) if row.escalation_reason else None
        ),
    )
