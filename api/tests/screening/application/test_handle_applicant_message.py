from datetime import date
from uuid import UUID

import pytest

from sazon.screening.application.dto import (
    ExperienceProposal,
    Extraction,
    ExtractionContext,
    LicenceProposal,
    LocationProposal,
    NameProposal,
    PlatformsProposal,
    ReplyContext,
)
from sazon.screening.application.errors import ConcurrentUpdate, ScreeningNotFound
from sazon.screening.domain.criteria import ClarificationReason, Criterion, Stage
from sazon.screening.domain.flow import (
    Ask,
    AskConsent,
    AskPlatforms,
    Clarify,
    Close,
    ConfirmRecap,
)
from sazon.screening.domain.outcome import DisqualificationReason, EscalationReason, OutcomeKind
from sazon.screening.domain.screening import (
    Accepted,
    ClarificationNeeded,
    Disqualified,
    Escalated,
    Role,
    Warned,
)
from sazon.screening.domain.values import Confidence, DeliveryExperience
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language
from support.fakes import ScriptedExtractor
from support.screening_app import EVERYTHING, ScreeningApp, extraction, proposed, qualify
from support.screening_builders import NOW

ANA = proposed(NameProposal("Ana García"), "soy Ana García")


@pytest.fixture
def app() -> ScreeningApp:
    return ScreeningApp()


@pytest.fixture
async def screening_id(app: ScreeningApp) -> ScreeningId:
    return await app.new_screening()


def last_reply_context(app: ScreeningApp) -> ReplyContext:
    return app.reply_writer.contexts[-1]


# ── extract ──────────────────────────────────────────────────────────────────────────────────


async def test_the_extractor_sees_what_was_asked_the_conversation_and_today(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    await app.turn(screening_id, "hola", extraction())
    context = app.extractor.contexts[-1]
    assert context.next_action == AskConsent()
    assert context.applicant_message == "hola"
    assert context.today == NOW.date()
    assert [m.text for m in context.recent_messages] == ["greeting[es]", "hola"]


# ── apply ────────────────────────────────────────────────────────────────────────────────────


async def test_consent_and_an_answer_in_one_message(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    reply = await app.turn(screening_id, "sí, soy Ana García", extraction(ANA, gives_consent=True))

    stored = app.stored(screening_id)
    assert stored.has_consent
    assert stored.answers[Criterion.FULL_NAME].raw_quote == "soy Ana García"
    assert [m.role for m in stored.transcript] == [Role.AGENT, Role.APPLICANT, Role.AGENT]
    assert reply == "reply[es]: Ask"
    context = last_reply_context(app)
    assert context.effects == (Accepted(Criterion.FULL_NAME, Confidence.HIGH, corrected=False),)
    assert context.next_action == Ask(Criterion.LOCATION)  # asked first, still unanswered


async def test_answers_wait_for_consent(app: ScreeningApp, screening_id: ScreeningId) -> None:
    await app.turn(screening_id, "soy Ana García", extraction(ANA))
    assert app.stored(screening_id).answers == {}
    assert last_reply_context(app).next_action == AskConsent()


async def test_declining_consent_closes_the_screening(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    await app.turn(screening_id, "no, gracias", extraction(ANA, gives_consent=False))
    outcome = app.stored(screening_id).outcome
    assert outcome is not None
    assert (outcome.kind, outcome.stage) == (OutcomeKind.OPTED_OUT, Stage.CONSENT)
    assert app.stored(screening_id).answers == {}


async def answered_up_to_experience(app: ScreeningApp, screening_id: ScreeningId) -> None:
    everything_but_apps = [
        p for p in EVERYTHING.answers if p.proposal.criterion is not Criterion.START_DATE
    ]
    two_years = proposed(ExperienceProposal(2), "2 años")
    answers = [
        two_years if p.proposal.criterion is Criterion.EXPERIENCE else p
        for p in everything_but_apps
    ]
    await app.turn(screening_id, "…", extraction(*answers, gives_consent=True))
    assert app.reply_writer.contexts[-1].next_action == AskPlatforms()


async def test_the_apps_answer_the_follow_up(app: ScreeningApp, screening_id: ScreeningId) -> None:
    await answered_up_to_experience(app, screening_id)

    apps = PlatformsProposal(("Glovo", "Uber Eats"), "Glovo y Uber Eats")
    await app.turn(screening_id, "Glovo y Uber Eats", extraction(platforms=apps))

    experience = app.stored(screening_id).answers[Criterion.EXPERIENCE].value
    assert experience == DeliveryExperience(2, ("Glovo", "Uber Eats"))
    assert last_reply_context(app).next_action == Ask(Criterion.START_DATE)


async def test_the_apps_are_asked_only_once(app: ScreeningApp, screening_id: ScreeningId) -> None:
    await answered_up_to_experience(app, screening_id)

    await app.turn(screening_id, "no me acuerdo", extraction())

    experience = app.stored(screening_id).answers[Criterion.EXPERIENCE].value
    assert experience == DeliveryExperience(2, ())
    assert last_reply_context(app).next_action == Ask(Criterion.START_DATE)


async def test_answers_are_applied_in_asking_order(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    vallecas = proposed(LocationProposal("Vallecas"), "Vallecas")
    await app.turn(
        screening_id, "Vallecas; Ana García", extraction(vallecas, ANA, gives_consent=True)
    )
    effects = last_reply_context(app).effects
    assert [e.criterion for e in effects if isinstance(e, Accepted)] == [
        Criterion.LOCATION,
        Criterion.FULL_NAME,
    ]


async def test_an_invalid_proposal_becomes_a_clarification(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    impossible = proposed(ExperienceProposal(-3), "menos tres años")
    await app.turn(screening_id, "...", extraction(impossible, gives_consent=True))

    reason = ClarificationReason.OUT_OF_RANGE
    context = last_reply_context(app)
    assert context.effects == (ClarificationNeeded(Criterion.EXPERIENCE, reason),)
    assert context.next_action == Clarify(Criterion.EXPERIENCE, reason)


async def test_an_unknown_place_is_clarified(app: ScreeningApp, screening_id: ScreeningId) -> None:
    narnia = proposed(LocationProposal("Narnia"), "Narnia")
    await app.turn(screening_id, "Narnia", extraction(narnia, gives_consent=True))
    reason = ClarificationReason.UNKNOWN_PLACE
    assert last_reply_context(app).effects == (ClarificationNeeded(Criterion.LOCATION, reason),)


async def test_a_knockout_stops_the_rest_of_the_message_being_applied(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    no_licence = proposed(LicenceProposal(held=False), "no tengo carnet")
    experience = proposed(ExperienceProposal(3, ("glovo",)), "3 años en Glovo")
    await app.turn(screening_id, "...", extraction(experience, no_licence, gives_consent=True))

    stored = app.stored(screening_id)
    assert last_reply_context(app).effects == (Disqualified(DisqualificationReason.NO_LICENCE),)
    assert Criterion.EXPERIENCE not in stored.answers
    assert isinstance(last_reply_context(app).next_action, Close)
    assert app.store.candidates == {}


async def test_an_unreadable_answer_is_clarified_unless_it_was_also_answered(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    unreadable = (Criterion.FULL_NAME, Criterion.LOCATION)
    await app.turn(
        screening_id, "...", extraction(ANA, gives_consent=True, not_understood=unreadable)
    )
    assert last_reply_context(app).effects[-1] == ClarificationNeeded(
        Criterion.LOCATION, ClarificationReason.AMBIGUOUS
    )
    assert Criterion.FULL_NAME in app.stored(screening_id).answers


async def test_a_yes_only_confirms_the_recap_when_the_recap_was_asked(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    await app.turn(screening_id, "sí", extraction(ANA, gives_consent=True, confirms_recap=True))
    assert app.stored(screening_id).is_open


async def test_leaving_wins_over_anything_else_in_the_message(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    await app.turn(screening_id, "...", extraction(ANA, gives_consent=True, wants_to_stop=True))
    stored = app.stored(screening_id)
    assert stored.outcome is not None
    assert stored.outcome.kind is OutcomeKind.OPTED_OUT
    assert stored.answers == {}


async def test_asking_for_a_human_escalates(app: ScreeningApp, screening_id: ScreeningId) -> None:
    await app.turn(screening_id, "quiero hablar con una persona", extraction(wants_human=True))
    assert last_reply_context(app).effects == (Escalated(EscalationReason.REQUESTED_HUMAN),)


async def test_answers_given_with_a_request_for_a_person_are_kept(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    await app.turn(
        screening_id,
        "Ana García. Prefiero hablar con una persona",
        extraction(ANA, gives_consent=True, wants_human=True),
    )
    stored = app.stored(screening_id)
    assert stored.outcome is not None
    assert stored.outcome.kind is OutcomeKind.ESCALATED
    assert Criterion.FULL_NAME in stored.answers


async def test_abuse_is_warned_once_then_escalated(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    await app.turn(screening_id, "…", extraction(abusive=True))
    assert last_reply_context(app).effects == (Warned(),)
    await app.turn(screening_id, "…", extraction(abusive=True))
    assert last_reply_context(app).effects == (Escalated(EscalationReason.ABUSE),)


async def test_an_abusive_request_for_a_person_is_escalated_as_abuse(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    await app.turn(screening_id, "…", extraction(abusive=True, wants_human=True))
    assert last_reply_context(app).effects == (Escalated(EscalationReason.ABUSE),)
    outcome = app.stored(screening_id).outcome
    assert outcome is not None
    assert outcome.escalation_reason is EscalationReason.ABUSE


async def test_a_message_after_the_outcome_changes_nothing_but_gets_a_reply(
    app: ScreeningApp,
) -> None:
    screening_id = await qualify(app)
    await app.turn(screening_id, "gracias", extraction(wants_to_stop=True))
    outcome = app.stored(screening_id).outcome
    assert outcome is not None
    assert outcome.kind is OutcomeKind.QUALIFIED
    assert last_reply_context(app).effects == ()


# ── reply ────────────────────────────────────────────────────────────────────────────────────


async def test_the_reply_follows_the_applicants_language(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    reply = await app.turn(screening_id, "hi", extraction(language=Language.ENGLISH))
    assert reply.startswith("reply[en]")
    stored = app.stored(screening_id)
    assert stored.language is Language.ENGLISH
    assert stored.transcript[-1].language is Language.ENGLISH


async def test_faq_answers_come_from_the_knowledge_base(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    app.knowledge.faq["pay"] = "€9/h"
    assert await app.turn(screening_id, "¿cuánto pagáis?", extraction(question="pay")) == "€9/h"

    await app.turn(screening_id, "¿hay bonus?", extraction(question="bonus"))
    context = last_reply_context(app)
    assert (context.question, context.faq_answer) == ("bonus", None)


# ── qualifying ───────────────────────────────────────────────────────────────────────────────


async def test_qualifying_creates_the_candidate_with_a_summary(app: ScreeningApp) -> None:
    screening_id = await app.new_screening()
    await app.turn(screening_id, "todo de una vez", EVERYTHING)
    assert last_reply_context(app).next_action == ConfirmRecap()
    assert app.store.candidates == {}

    await app.turn(screening_id, "sí, todo bien", extraction(confirms_recap=True))

    candidate = app.store.candidates[screening_id]
    assert candidate.full_name == "Ana García"
    assert (candidate.city, candidate.zone) == ("Madrid", "Vallecas")
    assert candidate.platforms == ("Glovo",)
    assert candidate.start_date == date(2026, 12, 14)
    assert candidate.raw_quotes["start_date"] == "el lunes"
    assert candidate.summary == f"summary of {screening_id}"


async def test_a_failed_summary_does_not_lose_the_candidate(app: ScreeningApp) -> None:
    app.summariser.available = False
    screening_id = await qualify(app)
    assert app.store.candidates[screening_id].summary is None


async def test_a_candidate_is_submitted_once(app: ScreeningApp) -> None:
    screening_id = await qualify(app)
    app.store.candidates.clear()
    await app.turn(screening_id, "gracias", extraction())
    assert app.store.candidates == {}


# ── failures ─────────────────────────────────────────────────────────────────────────────────


async def test_when_extraction_fails_the_message_is_kept_and_a_fixed_reply_sent(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    app.extractor.next = None  # the LLM is down
    assert await app.say(screening_id, "hola") == "unavailable[es]"
    texts = [m.text for m in app.stored(screening_id).transcript]
    assert texts == ["greeting[es]", "hola", "unavailable[es]"]


async def test_when_the_reply_fails_nothing_the_turn_applied_is_kept(
    app: ScreeningApp, screening_id: ScreeningId
) -> None:
    app.reply_writer.available = False
    assert (
        await app.turn(screening_id, "sí", extraction(ANA, gives_consent=True)) == "unavailable[es]"
    )
    stored = app.stored(screening_id)
    assert not stored.has_consent
    assert stored.answers == {}


async def test_a_concurrent_write_during_the_turn_is_detected() -> None:
    class ExtractorThatRaces(ScriptedExtractor):
        """While the LLM is reading, a second message lands and is saved."""

        app: ScreeningApp
        screening_id: ScreeningId

        async def extract(self, context: ExtractionContext) -> Extraction:
            other = await self.app.screenings.get(self.screening_id)
            other.receive("¿hola?", now=self.app.clock.now())
            await self.app.screenings.save(other)
            return extraction()

    racer = ExtractorThatRaces()
    app = ScreeningApp(extractor=racer)
    racer.app, racer.screening_id = app, await app.new_screening()
    with pytest.raises(ConcurrentUpdate):
        await app.say(racer.screening_id, "hola")


async def test_unknown_screening(app: ScreeningApp) -> None:
    with pytest.raises(ScreeningNotFound):
        await app.say(ScreeningId(UUID(int=999)), "hola")
