"""HandleApplicantMessage: one conversational turn, extract → apply → reply (architecture.md §3.5).

1. The applicant's message is saved first, so their words are never lost.
2. **Extract** (LLM call 1): the extractor reads the message into data. It changes nothing.
3. **Apply**: this use case turns the proposals into value objects and calls the aggregate, in an
   order the code chooses. The aggregate enforces every rule; nothing here decides eligibility.
4. **Reply** (LLM call 2): the reply writer words what the code decided, and what comes next.
5. If the turn qualified the applicant, the summary is written (still no transaction open).
6. The screening is saved. If the turn qualified the applicant, the candidate is created in the
   same transaction (the unit of work), so a qualified applicant can't miss the recruiters.

If either LLM call fails, nothing the turn did is kept except the applicant's message, and they
get a fixed reply asking them to send it again.

Erasure takes two messages. When the extractor reads a request to delete their data, the reply is
a fixed one asking them to answer with one word (BORRAR or DELETE). That word, checked here with
no LLM involved, erases the screening and any candidate together. A misread message can only
produce the question, never the erasure.
"""

import logging
import re
import unicodedata
from dataclasses import replace

from sazon.screening.application.dto import (
    AgentReplyResult,
    ApplicantMessage,
    AvailabilityProposal,
    Effect,
    ExperienceProposal,
    Extraction,
    ExtractionContext,
    LicenceProposal,
    LocationProposal,
    NameProposal,
    ProposedAnswer,
    QualifiedApplicant,
    ReplyContext,
    ScheduleProposal,
    StartDateProposal,
)
from sazon.screening.application.errors import AgentUnavailable
from sazon.screening.application.ports.outbound import (
    CandidatePipeline,
    Clock,
    KnowledgeBase,
    MessageExtractor,
    MessageTemplates,
    ReplyWriter,
    ScreeningRepository,
    ScreeningSummariser,
    ServiceAreaDirectory,
    UnitOfWork,
)
from sazon.screening.domain.criteria import ASKING_ORDER, ClarificationReason
from sazon.screening.domain.errors import InvalidAnswer
from sazon.screening.domain.flow import AskPlatforms, ConfirmRecap, next_action
from sazon.screening.domain.outcome import OutcomeKind
from sazon.screening.domain.screening import AnswerResult, Screening
from sazon.screening.domain.values import (
    Answer,
    AnswerValue,
    Availability,
    DeliveryExperience,
    DriversLicence,
    FullName,
    SchedulePreference,
    StartDate,
)
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language

logger = logging.getLogger(__name__)

ERASURE_WORDS = frozenset({"borrar", "delete"})

# The transcriber guesses a clip's language from its sounds, which says little about a few words
# that are mostly a name: "Uber Eats" said in Spanish came back as English "Uber it's". So a voice
# message this short only switches the language when the applicant asks for it.
SPOKEN_WORDS_TO_SWITCH = 4


class HandleApplicantMessage:
    def __init__(
        self,
        *,
        screenings: ScreeningRepository,
        candidates: CandidatePipeline,
        uow: UnitOfWork,
        clock: Clock,
        extractor: MessageExtractor,
        reply_writer: ReplyWriter,
        summariser: ScreeningSummariser,
        directory: ServiceAreaDirectory,
        knowledge: KnowledgeBase,
        templates: MessageTemplates,
    ) -> None:
        self._screenings = screenings
        self._candidates = candidates
        self._uow = uow  # qualifying and erasure: the screening and its candidate together
        self._clock = clock
        self._extractor = extractor
        self._reply_writer = reply_writer
        self._summariser = summariser
        self._directory = directory
        self._knowledge = knowledge
        self._templates = templates

    async def execute(self, message: ApplicantMessage) -> AgentReplyResult:
        # The applicant's words are safe before any LLM call.
        screening = await self._screenings.get(message.screening_id)
        screening.receive(message.text, now=self._clock.now())
        await self._screenings.save(screening)
        if self._confirms_erasure(screening, message.text):
            return await self._erase(screening)

        was_qualified = _is_qualified(screening)
        today = self._clock.now().date()
        try:
            extraction = await self._extractor.extract(
                ExtractionContext.of(screening, message.text, today=today, spoken=message.spoken)
            )
            short_clip = message.spoken and len(message.text.split()) < SPOKEN_WORDS_TO_SWITCH
            screening.follow_language(
                asked_for=extraction.asks_for_language,
                written_in=None if short_clip else extraction.written_in,
            )
            if extraction.wants_data_deleted:
                return await self._check_erasure(screening)
            effects = self._apply(screening, extraction)
            faq_answer = (
                self._knowledge.answer(extraction.question) if extraction.question else None
            )
            reply = await self._reply_writer.write(
                ReplyContext.of(
                    screening,
                    effects,
                    question=extraction.question,
                    faq_answer=faq_answer,
                    spoken=message.spoken,
                )
            )
        except AgentUnavailable:
            logger.exception("LLM unavailable for screening %s", message.screening_id)
            return await self._reply_unavailable(message.screening_id)

        screening.reply(reply, now=self._clock.now())
        newly_qualified = _is_qualified(screening) and not was_qualified
        summary = await self._summarise(screening) if newly_qualified else None

        if newly_qualified:
            async with self._uow:  # the screening and its candidate: all or nothing
                await self._screenings.save(screening)
                await self._candidates.submit(QualifiedApplicant.of(screening, summary))
                await self._uow.commit()
        else:
            await self._screenings.save(screening)
        return _result(screening, reply)

    # ── erasure: asked by the extractor, confirmed by a word ───────────────────────────────

    async def _check_erasure(self, screening: Screening) -> AgentReplyResult:
        """Nothing else in the message is applied: they may be about to erase it all."""
        reply = self._templates.erasure_check(screening.language)
        screening.reply(reply, now=self._clock.now())
        await self._screenings.save(screening)
        return _result(screening, reply)

    def _confirms_erasure(self, screening: Screening, text: str) -> bool:
        """The keyword, in answer to the erasure question (the message before theirs)."""
        transcript = screening.transcript
        asked = {self._templates.erasure_check(language) for language in Language}
        return (
            len(transcript) >= 2 and transcript[-2].text in asked and _bare(text) in ERASURE_WORDS
        )

    async def _erase(self, screening: Screening) -> AgentReplyResult:
        language = screening.language
        async with self._uow:  # the screening and its candidate: all or nothing
            screening.erase_personal_data(now=self._clock.now())
            await self._screenings.save(screening)
            await self._candidates.erase(screening.id)
            await self._uow.commit()
        return replace(_result(screening, self._templates.erased(language)), erased=True)

    # ── apply: the code decides, in an order it chooses ────────────────────────────────────

    def _apply(self, screening: Screening, extraction: Extraction) -> tuple[Effect, ...]:
        """Changes the aggregate in memory. Abuse and opting out win over anything else in the
        message. A request for a person comes after the answers in the same message, so the
        colleague who takes over has them (unless an answer ended the screening first)."""
        if not screening.is_open:
            return ()  # a thank-you after the outcome changes nothing; the reply still goes out
        now = self._clock.now()
        effects: list[Effect] = []

        if extraction.abusive:
            effects.append(screening.report_abuse(now=now, asks_for_person=extraction.wants_human))
        if screening.is_open and extraction.wants_to_stop:
            effects.append(screening.opt_out(now=now))
        if not screening.is_open:
            return tuple(effects)

        effects += self._apply_answers(screening, extraction)
        if screening.is_open and extraction.wants_human:
            effects.append(screening.request_human(now=now))
        return tuple(effects)

    def _apply_answers(self, screening: Screening, extraction: Extraction) -> list[Effect]:
        """Consent gates the answers, answers go in asking order, and the recap is only
        confirmed when the flow is actually asking for it."""
        now = self._clock.now()
        effects: list[Effect] = []

        asked_platforms = isinstance(next_action(screening), AskPlatforms)
        if not screening.has_consent:
            if extraction.gives_consent is None:
                return effects  # answers wait for consent; the reply asks for it again
            if not extraction.gives_consent:
                effects.append(screening.decline_consent(now=now))
                return effects
            screening.give_consent(now=now)

        answered = set()
        for proposed in sorted(
            extraction.answers, key=lambda a: ASKING_ORDER.index(a.proposal.criterion)
        ):
            effects.append(self._record(screening, proposed))
            answered.add(proposed.proposal.criterion)
            if not screening.is_open:
                return effects

        if screening.is_open and screening.asks_platforms_next:
            named = extraction.platforms
            if named is not None:
                effects.append(
                    screening.record_platforms(named.platforms, named.raw_quote, now=now)
                )
            elif asked_platforms:  # asked once: no answer about the apps closes it too
                effects.append(screening.record_platforms((), "", now=now))

        for criterion in extraction.not_understood:
            if criterion not in answered:
                reason = ClarificationReason.AMBIGUOUS
                effects.append(screening.reject_answer(criterion, reason, now=now))
                if not screening.is_open:
                    return effects

        if extraction.confirms_recap and isinstance(next_action(screening), ConfirmRecap):
            effects.append(screening.confirm_recap(now=now))
        return effects

    def _record(self, screening: Screening, proposed: ProposedAnswer) -> AnswerResult:
        now = self._clock.now()
        criterion = proposed.proposal.criterion
        try:
            value = self._to_value(proposed)
        except InvalidAnswer as invalid:
            return screening.reject_answer(criterion, invalid.reason, now=now)
        if value is None:
            return screening.reject_answer(criterion, ClarificationReason.UNKNOWN_PLACE, now=now)
        answer = Answer(value, raw_quote=proposed.raw_quote, confidence=proposed.confidence)
        return screening.record_answer(answer, now=now)

    def _to_value(self, proposed: ProposedAnswer) -> AnswerValue | None:
        """A value object for the proposal; None for a place the directory doesn't know."""
        match proposed.proposal:
            case NameProposal(full_name=full_name):
                return FullName(full_name)
            case LicenceProposal(held=held):
                return DriversLicence(held=held)
            case LocationProposal(place=place):
                return self._directory.resolve(place)
            case AvailabilityProposal(options=options):
                return Availability(options)
            case ScheduleProposal(shifts=shifts):
                return SchedulePreference(shifts)
            case ExperienceProposal(years=years, platforms=platforms):
                return DeliveryExperience(years, platforms)
            case StartDateProposal(on=on):
                return StartDate(on)

    # ── after the turn ─────────────────────────────────────────────────────────────────────

    async def _summarise(self, screening: Screening) -> str | None:
        try:
            return await self._summariser.summarise(screening)
        except AgentUnavailable:
            logger.exception("no summary for screening %s; submitting without one", screening.id)
            return None

    async def _reply_unavailable(self, screening_id: ScreeningId) -> AgentReplyResult:
        # Reload: discard whatever the failed turn applied in memory.
        screening = await self._screenings.get(screening_id)
        reply = self._templates.agent_unavailable(screening.language)
        screening.reply(reply, now=self._clock.now())
        await self._screenings.save(screening)
        return _result(screening, reply)


def _is_qualified(screening: Screening) -> bool:
    return screening.outcome is not None and screening.outcome.kind is OutcomeKind.QUALIFIED


def _result(screening: Screening, reply: str) -> AgentReplyResult:
    outcome = screening.outcome.kind if screening.outcome else None
    return AgentReplyResult(screening.id, reply, screening.current_stage, outcome)


def _bare(text: str) -> str:
    """Lower case, no accents or punctuation: "¡Borrar!" becomes "borrar"."""
    plain = unicodedata.normalize("NFKD", text.casefold())
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w\s]", " ", plain).split())
