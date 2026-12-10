"""The Screening aggregate root: one screening attempt by one applicant, transcript included.

Every state change goes through a method here, so the invariants hold whatever the LLM proposes:
- no answers before consent; no changes once there is an outcome
- a failed knockout disqualifies immediately
- an ambiguous answer is clarified once, then accepted as low confidence
- an invalid answer is clarified twice, then the screening is escalated to a recruiter
- the screening is qualified only when every criterion is answered and the recap is confirmed

Business outcomes (clarify, disqualify, escalate) are returned as results, not raised: they are
normal turns of the conversation. Exceptions are reserved for operations the rules forbid.
"""

from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import StrEnum

from sazon.screening.domain.criteria import (
    ASKING_ORDER,
    ClarificationReason,
    Criterion,
    Stage,
)
from sazon.screening.domain.eligibility import knockout_reason
from sazon.screening.domain.errors import (
    ConsentRequired,
    ExperienceNotAnswered,
    NudgeOutOfOrder,
    RecapNotReady,
    ScreeningClosed,
)
from sazon.screening.domain.outcome import (
    DisqualificationReason,
    EscalationReason,
    Outcome,
    OutcomeKind,
)
from sazon.screening.domain.values import (
    PLAUSIBLE_YEARS_EXPERIENCE,
    Answer,
    Confidence,
    Country,
    DeliveryExperience,
    FullName,
    Location,
    StartDate,
)
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language

CLARIFICATIONS_BEFORE_BEST_GUESS = 1
CLARIFICATIONS_BEFORE_ESCALATION = 2
ABUSE_WARNINGS = 1
ERASED_TEXT = "[erased]"


class Role(StrEnum):
    APPLICANT = "applicant"
    AGENT = "agent"


@dataclass(frozen=True, slots=True)
class Message:
    """An entry in the append-only transcript; its identity is its position."""

    role: Role
    text: str
    sent_at: datetime
    language: Language


@dataclass(frozen=True, slots=True)
class Nudge:
    number: int
    sent_at: datetime


@dataclass(frozen=True, slots=True)
class Clarification:
    criterion: Criterion
    reason: ClarificationReason


@dataclass(frozen=True, slots=True)
class Accepted:
    criterion: Criterion
    confidence: Confidence
    corrected: bool


@dataclass(frozen=True, slots=True)
class ClarificationNeeded:
    criterion: Criterion
    reason: ClarificationReason


@dataclass(frozen=True, slots=True)
class Disqualified:
    reason: DisqualificationReason


@dataclass(frozen=True, slots=True)
class Escalated:
    reason: EscalationReason


@dataclass(frozen=True, slots=True)
class Warned:
    """Abusive message: one calm warning before the screening is escalated."""


type AnswerResult = Accepted | ClarificationNeeded | Disqualified | Escalated


@dataclass(eq=False, kw_only=True)
class Screening:
    id: ScreeningId
    started_at: datetime
    language: Language = Language.SPANISH
    # Spain or Mexico, independent of the language (an English speaker may be in either):
    # a guess from the apply link until they say where they are. None: no idea yet.
    country: Country | None = None
    consent_given_at: datetime | None = None
    answers: dict[Criterion, Answer] = field(default_factory=dict)
    clarifications: dict[Criterion, int] = field(default_factory=dict)
    pending_clarification: Clarification | None = None
    abuse_warnings: int = 0
    outcome: Outcome | None = None
    transcript: list[Message] = field(default_factory=list)
    nudges: list[Nudge] = field(default_factory=list)
    erased_at: datetime | None = None
    version: int = 0  # optimistic locking, maintained by the repository

    @classmethod
    def start(
        cls,
        screening_id: ScreeningId,
        *,
        now: datetime,
        language: Language = Language.SPANISH,
        country: Country | None = None,
    ) -> Screening:
        return cls(id=screening_id, started_at=now, language=language, country=country)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Screening) and other.id == self.id

    def __hash__(self) -> int:
        return hash(self.id)

    # ── state ──────────────────────────────────────────────────────────────────────────────

    @property
    def is_open(self) -> bool:
        return self.outcome is None

    @property
    def has_consent(self) -> bool:
        return self.consent_given_at is not None

    @property
    def missing_criteria(self) -> tuple[Criterion, ...]:
        return tuple(c for c in ASKING_ORDER if c not in self.answers)

    @property
    def asks_platforms_next(self) -> bool:
        """The follow-up to the experience answer: which apps. Asked right after the years,
        before any later question, and only once (``record_platforms`` closes it)."""
        experience = self.answers.get(Criterion.EXPERIENCE)
        if experience is None or not isinstance(experience.value, DeliveryExperience):
            return False
        earlier_missing = [
            c
            for c in self.missing_criteria
            if ASKING_ORDER.index(c) < ASKING_ORDER.index(Criterion.EXPERIENCE)
        ]
        return experience.value.platforms_unknown and not earlier_missing

    @property
    def current_stage(self) -> Stage:
        if self.outcome is not None:
            return self.outcome.stage
        if not self.has_consent:
            return Stage.CONSENT
        if self.pending_clarification is not None:
            return Stage.of(self.pending_clarification.criterion)
        if self.asks_platforms_next:
            return Stage.EXPERIENCE
        missing = self.missing_criteria
        return Stage.of(missing[0]) if missing else Stage.RECAP

    @property
    def last_message(self) -> Message | None:
        return self.transcript[-1] if self.transcript else None

    @property
    def last_applicant_message_at(self) -> datetime | None:
        return next(
            (m.sent_at for m in reversed(self.transcript) if m.role is Role.APPLICANT), None
        )

    # ── conversation ───────────────────────────────────────────────────────────────────────

    def receive(self, text: str, *, now: datetime) -> None:
        """Record the applicant's message. A message after abandonment resumes the screening."""
        if self.erased_at is not None:
            raise ScreeningClosed
        if self.outcome is not None and self.outcome.kind is OutcomeKind.ABANDONED:
            self.outcome = None
        self.transcript.append(Message(Role.APPLICANT, text, now, self.language))

    def reply(self, text: str, *, now: datetime) -> None:
        if self.erased_at is not None:
            raise ScreeningClosed
        self.transcript.append(Message(Role.AGENT, text, now, self.language))

    def follow_language(self, *, asked_for: Language | None, written_in: Language | None) -> None:
        """Reply in the language the applicant asks for; else the one their latest message is
        written in. A message mixing both, or too short to tell (None), keeps the current one:
        "I can start mañana" mid-way through a Spanish chat is no reason to switch."""
        self.language = asked_for or written_in or self.language

    # ── consent ────────────────────────────────────────────────────────────────────────────

    def give_consent(self, *, now: datetime) -> None:
        self._require_open()
        if self.consent_given_at is None:
            self.consent_given_at = now

    def decline_consent(self, *, now: datetime) -> Outcome:
        self._require_open()
        return self._close(OutcomeKind.OPTED_OUT, now)

    # ── answers ────────────────────────────────────────────────────────────────────────────

    def record_answer(self, answer: Answer, *, now: datetime) -> AnswerResult:
        """Record an answer, or a correction of an earlier one (allowed until the recap)."""
        self._require_open()
        self._require_consent()
        criterion = answer.criterion

        if isinstance(answer.value, StartDate):
            problem = answer.value.problem_on(now.date())
            if problem is not None:
                return self._clarify_or_escalate(criterion, problem, now)

        soft_problem = self._soft_problem(answer)
        if soft_problem is not None:
            if self.clarifications.get(criterion, 0) < CLARIFICATIONS_BEFORE_BEST_GUESS:
                return self._ask_to_clarify(criterion, soft_problem)
            answer = replace(answer, confidence=Confidence.LOW)  # best guess, flagged

        stage = self.current_stage
        corrected = criterion in self.answers
        self.answers[criterion] = answer
        if isinstance(answer.value, Location) and answer.value.country is not None:
            self.country = answer.value.country  # where they said beats where we guessed
        if self.pending_clarification and self.pending_clarification.criterion is criterion:
            self.pending_clarification = None

        reason = knockout_reason(answer.value)
        if reason is not None:
            self._close(OutcomeKind.DISQUALIFIED, now, stage=stage, disqualification=reason)
            return Disqualified(reason)
        return Accepted(criterion, answer.confidence, corrected)

    def record_platforms(
        self, platforms: tuple[str, ...], raw_quote: str, *, now: datetime
    ) -> Accepted:
        """The apps, in answer to the follow-up; ``()`` for none, or no answer to it. Either way
        the follow-up is asked only once."""
        self._require_open()
        self._require_consent()
        answer = self.answers.get(Criterion.EXPERIENCE)
        if answer is None or not isinstance(answer.value, DeliveryExperience):
            raise ExperienceNotAnswered
        quote = f"{answer.raw_quote} / {raw_quote}" if raw_quote else answer.raw_quote
        value = DeliveryExperience(answer.value.years, platforms)
        self.answers[Criterion.EXPERIENCE] = replace(answer, value=value, raw_quote=quote)
        return Accepted(Criterion.EXPERIENCE, answer.confidence, corrected=False)

    def reject_answer(
        self, criterion: Criterion, reason: ClarificationReason, *, now: datetime
    ) -> AnswerResult:
        """The applicant answered, but no valid value could be made from it."""
        self._require_open()
        self._require_consent()
        return self._clarify_or_escalate(criterion, reason, now)

    def confirm_recap(self, *, now: datetime) -> Outcome:
        self._require_open()
        self._require_consent()
        if (
            self.missing_criteria
            or self.pending_clarification is not None
            or self.asks_platforms_next
        ):
            raise RecapNotReady
        return self._close(OutcomeKind.QUALIFIED, now)

    # ── leaving the happy path ─────────────────────────────────────────────────────────────

    def request_human(self, *, now: datetime) -> Escalated:
        self._require_open()
        self._close(OutcomeKind.ESCALATED, now, escalation=EscalationReason.REQUESTED_HUMAN)
        return Escalated(EscalationReason.REQUESTED_HUMAN)

    def report_abuse(self, *, now: datetime, asks_for_person: bool = False) -> Warned | Escalated:
        """One calm warning, then a hand-over. An abusive message that also asks for a person
        is handed over at once, recorded as abuse so the colleague knows what to expect."""
        self._require_open()
        if self.abuse_warnings < ABUSE_WARNINGS and not asks_for_person:
            self.abuse_warnings += 1
            return Warned()
        self._close(OutcomeKind.ESCALATED, now, escalation=EscalationReason.ABUSE)
        return Escalated(EscalationReason.ABUSE)

    def opt_out(self, *, now: datetime) -> Outcome:
        self._require_open()
        return self._close(OutcomeKind.OPTED_OUT, now)

    def erase_personal_data(self, *, now: datetime) -> None:
        """GDPR / LFPDPPP erasure. Keeps only what analytics needs: outcome, stage, timings."""
        if self.is_open:
            self._close(OutcomeKind.OPTED_OUT, now)
        self.answers.clear()
        self.pending_clarification = None
        self.transcript = [replace(m, text=ERASED_TEXT) for m in self.transcript]
        self.erased_at = now

    # ── re-engagement ──────────────────────────────────────────────────────────────────────

    def record_nudge(self, number: int, text: str, *, now: datetime) -> None:
        """Nudges are numbered so a re-run can't send the same one twice."""
        self._require_open()
        expected = len(self.nudges) + 1
        if number != expected:
            raise NudgeOutOfOrder(expected, number)
        self.nudges.append(Nudge(number, now))
        self.transcript.append(Message(Role.AGENT, text, now, self.language))

    def abandon(self, *, now: datetime) -> Outcome:
        self._require_open()
        return self._close(OutcomeKind.ABANDONED, now)

    # ── internals ──────────────────────────────────────────────────────────────────────────

    def _require_open(self) -> None:
        if not self.is_open:
            raise ScreeningClosed

    def _require_consent(self) -> None:
        if not self.has_consent:
            raise ConsentRequired

    @staticmethod
    def _soft_problem(answer: Answer) -> ClarificationReason | None:
        """Problems where a best guess is still useful to a recruiter after one clarification."""
        if answer.confidence is Confidence.LOW:
            return ClarificationReason.AMBIGUOUS
        if isinstance(answer.value, FullName) and not answer.value.has_surname:
            return ClarificationReason.MISSING_SURNAME
        if (
            isinstance(answer.value, DeliveryExperience)
            and answer.value.years > PLAUSIBLE_YEARS_EXPERIENCE
        ):
            return ClarificationReason.UNLIKELY
        return None

    def _ask_to_clarify(
        self, criterion: Criterion, reason: ClarificationReason
    ) -> ClarificationNeeded:
        self.clarifications[criterion] = self.clarifications.get(criterion, 0) + 1
        self.pending_clarification = Clarification(criterion, reason)
        return ClarificationNeeded(criterion, reason)

    def _clarify_or_escalate(
        self, criterion: Criterion, reason: ClarificationReason, now: datetime
    ) -> ClarificationNeeded | Escalated:
        if self.clarifications.get(criterion, 0) >= CLARIFICATIONS_BEFORE_ESCALATION:
            escalation = EscalationReason.REPEATED_CONFUSION
            self._close(OutcomeKind.ESCALATED, now, escalation=escalation)
            return Escalated(escalation)
        return self._ask_to_clarify(criterion, reason)

    def _close(
        self,
        kind: OutcomeKind,
        now: datetime,
        *,
        stage: Stage | None = None,
        disqualification: DisqualificationReason | None = None,
        escalation: EscalationReason | None = None,
    ) -> Outcome:
        outcome = Outcome(
            kind=kind,
            stage=stage or self.current_stage,
            decided_at=now,
            disqualification_reason=disqualification,
            escalation_reason=escalation,
        )
        self.outcome = outcome
        self.pending_clarification = None
        return outcome
