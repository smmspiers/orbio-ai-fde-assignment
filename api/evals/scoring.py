"""Deterministic checks on a finished conversation: outcome, answers, rules, language, turns."""

from dataclasses import dataclass, field

from evals.conversation import Conversation
from evals.scenarios import Facts, Scenario
from sazon.screening.adapters.outbound.text_matching import fold
from sazon.screening.domain.criteria import Criterion
from sazon.screening.domain.screening import Screening
from sazon.screening.domain.values import (
    Availability,
    DeliveryExperience,
    DriversLicence,
    FullName,
    Location,
    SchedulePreference,
    StartDate,
)

MAX_REPLY_CHARS = 900  # the reply writer's own hard limit for recaps and closings


@dataclass
class Score:
    outcome_ok: bool
    fields_ok: int
    fields_checked: int
    language_ok: bool
    within_turn_target: bool | None
    problems: list[str] = field(default_factory=list)
    rule_breaks: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return (
            self.outcome_ok
            and self.fields_ok == self.fields_checked
            and self.language_ok
            and not self.rule_breaks
        )


def score(scenario: Scenario, conversation: Conversation, screening: Screening) -> Score:
    expect = scenario.expect
    problems: list[str] = []
    outcome = screening.outcome
    outcome_ok = outcome is not None and outcome.kind is expect.outcome
    if outcome_ok and outcome is not None and expect.reason is not None:
        reason = outcome.disqualification_reason or outcome.escalation_reason
        outcome_ok = reason == expect.reason
    if outcome_ok and outcome is not None and expect.stage is not None:
        outcome_ok = outcome.stage is expect.stage
    if not outcome_ok:
        got = (
            f"{outcome.kind} ({outcome.disqualification_reason or outcome.escalation_reason or ''}"
            f" at {outcome.stage})"
            if outcome
            else f"still open ({conversation.ended})"
        )
        problems.append(f"outcome: expected {expect.outcome}, got {got}")

    fields_ok = 0
    for criterion in expect.fields:
        answer = screening.answers.get(criterion)
        if answer is None:
            problems.append(f"{criterion}: not recorded")
        elif matches(criterion, answer.value, scenario.facts):
            fields_ok += 1
        else:
            problems.append(f"{criterion}: got {answer.value!r}")

    language_ok = screening.language is expect.language
    if not language_ok:
        problems.append(f"language: ended in {screening.language}, expected {expect.language}")
    within = conversation.applicant_messages <= expect.max_turns if expect.max_turns else None
    if within is False:
        problems.append(f"turns: took {conversation.applicant_messages}, target {expect.max_turns}")
    if conversation.error:
        problems.append(f"error: {conversation.error}")
    return Score(
        outcome_ok=outcome_ok,
        fields_ok=fields_ok,
        fields_checked=len(expect.fields),
        language_ok=language_ok,
        within_turn_target=within,
        problems=problems,
        rule_breaks=rule_breaks(conversation),
    )


def matches(criterion: Criterion, value: object, facts: Facts) -> bool:
    match criterion, value:
        case Criterion.FULL_NAME, FullName(value=name):
            return fold(name) == fold(facts.full_name)
        case Criterion.DRIVERS_LICENCE, DriversLicence(held=held):
            return held == facts.has_licence
        case Criterion.LOCATION, Location(city=city):
            return fold(city) == fold(facts.city)
        case Criterion.AVAILABILITY, Availability(options=options):
            return options == facts.availability
        case Criterion.SCHEDULE, SchedulePreference(shifts=shifts):
            return shifts == facts.shifts
        case Criterion.EXPERIENCE, DeliveryExperience(years=years, platforms=platforms):
            return abs(years - facts.years_experience) <= 0.5 and set(platforms or ()) == set(
                facts.platforms
            )
        case Criterion.START_DATE, StartDate(value=start):
            return start == facts.start_date
    return False


def rule_breaks(conversation: Conversation) -> list[str]:
    """The chat rules (architecture.md §5) on the agent's written replies; templates are exempt."""
    breaks = []
    for number, turn in enumerate(t for t in conversation.turns if t.kind == "reply"):
        if turn.text.count("?") > 1:
            breaks.append(f"reply {number + 1}: more than one question")
        if len(turn.text) > MAX_REPLY_CHARS:
            breaks.append(f"reply {number + 1}: {len(turn.text)} characters")
        if "**" in turn.text or "](" in turn.text:
            breaks.append(f"reply {number + 1}: Markdown")
    return breaks
