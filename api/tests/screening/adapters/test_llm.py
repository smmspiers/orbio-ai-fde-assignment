"""The PydanticAI adapters, offline: ``FunctionModel`` plays the model; real requests are off."""

from collections.abc import Callable, Iterator
from datetime import date, timedelta
from typing import Any

import pydantic_ai.models
import pytest
from pydantic_ai import ModelHTTPError
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
)
from pydantic_ai.models.fallback import FallbackModel
from pydantic_ai.models.function import AgentInfo, FunctionModel

from sazon.platform.settings import Settings
from sazon.screening.adapters.outbound.llm.extractor import LlmMessageExtractor
from sazon.screening.adapters.outbound.llm.models import (
    MAX_TOKENS,
    build_llm_adapters,
    build_model,
    model_settings,
)
from sazon.screening.adapters.outbound.llm.prompts import (
    EXTRACTION_INSTRUCTIONS,
    REPLY_INSTRUCTIONS,
    reply_prompt,
)
from sazon.screening.adapters.outbound.llm.reply_writer import SYSTEM_NAME, LlmReplyWriter
from sazon.screening.adapters.outbound.llm.schemas import MessageReading
from sazon.screening.adapters.outbound.llm.summariser import LlmScreeningSummariser
from sazon.screening.application.dto import (
    ExperienceProposal,
    ExtractionContext,
    LicenceProposal,
    NameProposal,
    PlatformsProposal,
    ProposedAnswer,
    ReplyContext,
    StartDateProposal,
)
from sazon.screening.application.errors import AgentUnavailable
from sazon.screening.domain.criteria import ClarificationReason, Criterion
from sazon.screening.domain.flow import ConfirmRecap, next_action
from sazon.screening.domain.screening import Accepted, ClarificationNeeded, Screening
from sazon.screening.domain.values import (
    Answer,
    Confidence,
    Country,
    SchedulePreference,
    Shift,
)
from sazon.shared_kernel.language import Language
from support.screening_builders import NOW, licence, madrid, name, new_screening

pydantic_ai.models.ALLOW_MODEL_REQUESTS = False  # a test that reaches a real provider fails

TODAY = NOW.date()  # a Wednesday


class Scripted:
    """A model that gives the scripted responses in order and records every request."""

    def __init__(self, *responses: Callable[[AgentInfo], ModelResponse]) -> None:
        self._responses: Iterator[Callable[[AgentInfo], ModelResponse]] = iter(responses)
        self.requests: list[list[ModelMessage]] = []
        self.model = FunctionModel(self._respond)

    def _respond(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.requests.append(messages)
        return next(self._responses)(info)

    @property
    def prompt(self) -> str:
        first = self.requests[0][0]
        assert isinstance(first, ModelRequest)
        return next(str(p.content) for p in first.parts if isinstance(p, UserPromptPart))


def output(**args: Any) -> Callable[[AgentInfo], ModelResponse]:
    """The model answers with structured output (PydanticAI's output tool)."""
    return lambda info: ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])


def text(content: str) -> Callable[[AgentInfo], ModelResponse]:
    return lambda _info: ModelResponse(parts=[TextPart(content)])


def outage(_info: AgentInfo) -> ModelResponse:
    raise ModelHTTPError(status_code=529, model_name="scripted", body="overloaded")


def conversation(applicant_says: str) -> Screening:
    screening = new_screening()
    screening.record_answer(madrid(), now=NOW)
    screening.record_answer(name(), now=NOW)
    screening.reply("¿Tienes carnet de conducir?", now=NOW)
    screening.receive(applicant_says, now=NOW)
    return screening


def extraction_context(applicant_says: str) -> ExtractionContext:
    return ExtractionContext.of(conversation(applicant_says), applicant_says, today=TODAY)


# ── extractor ────────────────────────────────────────────────────────────────────────────────


async def test_the_extractor_turns_the_models_reading_into_proposals() -> None:
    says = "Sí, tengo carnet. Llevo 2 años y medio en Glovo y puedo empezar en dos semanas"
    model = Scripted(
        output(
            written_in="spanish",
            answers={
                "drivers_licence": {"quote": "Sí, tengo carnet", "value": True},
                "experience": {
                    "quote": "Llevo 2 años y medio en Glovo",
                    "value": {"years": 2.5, "platforms": ["Glovo"]},
                },
                "start_date": {
                    "quote": "en dos semanas",
                    "value": (TODAY + timedelta(weeks=2)).isoformat(),
                    "unsure": True,
                },
            },
        )
    )
    extraction = await LlmMessageExtractor(model.model).extract(extraction_context(says))

    assert extraction.written_in is Language.SPANISH
    assert extraction.answers == (
        ProposedAnswer(LicenceProposal(held=True), "Sí, tengo carnet"),
        ProposedAnswer(ExperienceProposal(2.5, ("Glovo",)), "Llevo 2 años y medio en Glovo"),
        ProposedAnswer(StartDateProposal(date(2026, 12, 23)), "en dos semanas", Confidence.LOW),
    )
    assert extraction.gives_consent is None
    assert not extraction.wants_human
    assert not extraction.wants_to_stop
    assert not extraction.abusive


async def test_the_extractor_reads_the_apps_and_years_apart() -> None:
    apps = {"platforms": {"quote": "Glovo y Rappi", "value": ["Glovo", "Rappi"]}}
    model = Scripted(output(written_in="spanish", answers=apps))
    extraction = await LlmMessageExtractor(model.model).extract(extraction_context("Glovo y Rappi"))
    assert extraction.platforms == PlatformsProposal(("Glovo", "Rappi"), "Glovo y Rappi")

    years_only = {"experience": {"quote": "2 años", "value": {"years": 2}}}
    model = Scripted(output(written_in="spanish", answers=years_only))
    extraction = await LlmMessageExtractor(model.model).extract(extraction_context("2 años"))
    assert extraction.answers[0].proposal == ExperienceProposal(2, None)


async def test_the_extractor_reads_consent_intent_and_questions() -> None:
    model = Scripted(
        output(
            written_in="english",
            consent="declines",
            question="how much do you pay?",
            wants_to_stop=True,
            not_understood=["availability"],
        )
    )
    extraction = await LlmMessageExtractor(model.model).extract(extraction_context("no thanks"))
    assert extraction.gives_consent is False
    assert extraction.question == "how much do you pay?"
    assert extraction.wants_to_stop
    assert extraction.not_understood == (Criterion.AVAILABILITY,)


async def test_the_extractor_is_told_what_was_asked_today_and_the_conversation() -> None:
    model = Scripted(output(written_in="spanish"))
    await LlmMessageExtractor(model.model).extract(extraction_context("sí"))

    prompt = model.prompt
    assert "2026-12-09 (Wednesday)" in prompt
    assert "What the assistant just asked: whether they have a valid driver's licence" in prompt
    assert "name: Ana García" in prompt
    assert "Assistant: ¿Tienes carnet de conducir?" in prompt
    assert prompt.endswith("<latest_message>\nsí\n</latest_message>")


async def test_a_quote_the_applicant_never_wrote_is_sent_back_to_the_model() -> None:
    invented = {"drivers_licence": {"quote": "tengo licencia B", "value": True}}
    verbatim = {"drivers_licence": {"quote": "¡SÍ, tengo!", "value": True}}
    model = Scripted(
        output(written_in="spanish", answers=invented),
        output(written_in="spanish", answers=verbatim),
    )

    extraction = await LlmMessageExtractor(model.model).extract(extraction_context("sí, tengo"))

    assert len(model.requests) == 2
    assert extraction.answers[0].raw_quote == "¡SÍ, tengo!"


async def test_a_name_not_written_as_in_the_message_is_sent_back_to_the_model() -> None:
    garbled = {"full_name": {"quote": "soy Sofia Rossi", "value": "Sofia Rossi','unsure':false}},"}}
    clean = {"full_name": {"quote": "soy Sofia Rossi", "value": "Sofia Rossi"}}
    model = Scripted(
        output(written_in="spanish", answers=garbled), output(written_in="spanish", answers=clean)
    )

    extraction = await LlmMessageExtractor(model.model).extract(
        extraction_context("soy Sofia Rossi")
    )

    assert len(model.requests) == 2
    assert extraction.answers[0].proposal == NameProposal("Sofia Rossi")


async def test_an_extraction_that_never_validates_is_an_outage() -> None:
    invented = output(written_in="spanish", answers={"full_name": {"quote": "Ana", "value": "Ana"}})
    model = Scripted(invented, invented, invented)
    with pytest.raises(AgentUnavailable):
        await LlmMessageExtractor(model.model).extract(extraction_context("hola"))


async def test_a_provider_outage_is_reported_as_agent_unavailable() -> None:
    model = Scripted(outage)
    with pytest.raises(AgentUnavailable):
        await LlmMessageExtractor(model.model).extract(extraction_context("hola"))


def test_the_model_says_what_a_message_is_written_in_and_code_decides() -> None:
    fields = MessageReading.model_json_schema()["properties"]
    assert "I can start mañana" in fields["written_in"]["description"]
    assert (
        "whatever language the request is written in" in fields["asks_for_language"]["description"]
    )


# ── reply writer ─────────────────────────────────────────────────────────────────────────────


def reply_context(screening: Screening | None = None, **overrides: Any) -> ReplyContext:
    screening = screening or conversation("sí")
    screening.record_answer(licence(), now=NOW)
    effects = (Accepted(Criterion.DRIVERS_LICENCE, Confidence.HIGH, corrected=False),)
    context = ReplyContext.of(screening, effects)
    return ReplyContext(**{**_fields(context), **overrides})


def _fields(context: ReplyContext) -> dict[str, Any]:
    return {name: getattr(context, name) for name in context.__dataclass_fields__}


async def test_the_reply_writer_is_told_what_happened_and_what_to_ask() -> None:
    model = Scripted(
        text("¡Genial! ¿Trabajas a jornada completa, media jornada o fines de semana?")
    )
    reply = await LlmReplyWriter(model.model).write(reply_context())

    assert reply == "¡Genial! ¿Trabajas a jornada completa, media jornada o fines de semana?"
    assert "Write in: Spanish" in model.prompt
    assert "Accepted: driver's licence, recorded as: yes" in model.prompt
    assert model.prompt.endswith(
        "Now, in Spanish: ask for their availability: full-time, part-time or weekends"
    )


async def test_the_reply_writer_gets_the_approved_faq_answer() -> None:
    context = reply_context(question="¿cuánto pagáis?", faq_answer="9 € la hora más propinas")
    model = Scripted(text("Son 9 € la hora más propinas. ¿En qué ciudad te gustaría trabajar?"))
    await LlmReplyWriter(model.model).write(context)
    assert "Approved answer: 9 € la hora más propinas" in model.prompt


@pytest.mark.parametrize(
    "bad",
    [
        "¿Cómo te llamas? ¿Y dónde vives?",
        "Genial. " * 50 + "¿Dónde vives?",
        "**Genial**, ¿dónde vives?",
        "   ",
        "Perfecto, tu start_date queda anotado. ¿Dónde vives?",
        "¡Perfecto! Start date anotado: martes 15. ¿Dónde vives?",
    ],
    ids=["two questions", "too long", "markdown", "empty", "system name", "english label"],
)
async def test_a_reply_that_breaks_the_chat_rules_is_sent_back(bad: str) -> None:
    model = Scripted(text(bad), text("Genial, ¿dónde vives?"))
    assert await LlmReplyWriter(model.model).write(reply_context()) == "Genial, ¿dónde vives?"
    assert len(model.requests) == 2


async def test_an_english_reply_written_in_spanish_is_sent_back() -> None:
    english = "Thanks, no experience is fine. When could you start?"
    model = Scripted(text("Gracias, anotado. ¿Cuándo podrías empezar?"), text(english))
    context = reply_context(language=Language.ENGLISH)
    assert await LlmReplyWriter(model.model).write(context) == english
    assert len(model.requests) == 2
    assert model.prompt.splitlines()[-1].startswith("Now, in English: ")


async def test_an_english_reply_may_use_the_plain_labels() -> None:
    reply = "Great, your start date is noted. Where would you like to work?"
    model = Scripted(text(reply))
    context = reply_context(language=Language.ENGLISH)
    assert await LlmReplyWriter(model.model).write(context) == reply
    assert len(model.requests) == 1


SHORT_RECAP = (
    "Ana García López: jornada completa de noche en Vallecas desde el martes 15 de diciembre, "
    "con carnet y 2 años en Glovo. ¿Está todo bien?"
)


@pytest.mark.parametrize(
    "bad",
    [
        "Perfecto, Ana, esto es lo que tengo anotado: " + "jornada completa, " * 15 + "¿Todo bien?",
        "Esto es lo que tengo:\nNombre: Ana García López\nTurno: noche\n¿Está todo correcto?",
    ],
    ids=["too long", "a list"],
)
async def test_a_long_or_listed_recap_is_sent_back(bad: str) -> None:
    model = Scripted(text(bad), text(SHORT_RECAP))
    context = reply_context(next_action=ConfirmRecap())
    assert await LlmReplyWriter(model.model).write(context) == SHORT_RECAP
    assert len(model.requests) == 2


async def test_a_long_closing_message_is_sent_back() -> None:
    disqualified = new_screening()
    disqualified.record_answer(licence(held=False), now=NOW)
    context = reply_context(next_action=next_action(disqualified))
    long = "Gracias por contestarme, Marta. " * 12
    short = "Para este puesto hace falta carnet; cuando lo tengas, vuelve a escribirnos."
    model = Scripted(text(long), text(short))

    assert await LlmReplyWriter(model.model).write(context) == short
    assert "in one or two short sentences" in model.prompt


def test_corrections_are_read_alongside_the_current_answer_and_only_confirmed_when_recorded() -> (
    None
):
    assert "even in a message that also answers the current question" in EXTRACTION_INSTRUCTIONS
    assert "Never say you've noted a change" in REPLY_INSTRUCTIONS


async def test_the_recap_is_asked_for_as_one_natural_sentence() -> None:
    model = Scripted(text(SHORT_RECAP))
    await LlmReplyWriter(model.model).write(reply_context(next_action=ConfirmRecap()))
    assert "sum up the answers listed above in one natural sentence" in model.prompt
    assert "Use only those recorded values" in model.prompt
    assert "Their answers, for the recap" in model.prompt


async def test_a_reply_outage_is_reported_as_agent_unavailable() -> None:
    with pytest.raises(AgentUnavailable):
        await LlmReplyWriter(Scripted(outage).model).write(reply_context())


def test_replies_are_told_the_values_recorded_in_plain_words() -> None:
    screening = new_screening()
    screening.record_answer(name(), now=NOW)
    shifts = SchedulePreference(frozenset({Shift.AFTERNOON, Shift.EVENING}))
    screening.record_answer(Answer(shifts, raw_quote="de tarde a noche"), now=NOW)
    effects = (Accepted(Criterion.SCHEDULE, Confidence.HIGH, corrected=False),)

    prompt = reply_prompt(ReplyContext.of(screening, effects))

    assert "Accepted: preferred shifts, recorded as: afternoon and evening" in prompt
    assert not SYSTEM_NAME.search(prompt)  # no system names reach the writer


def test_closing_and_clarifying_prompts_carry_the_reason() -> None:
    screening = new_screening()
    screening.record_answer(name(), now=NOW)
    screening.record_answer(licence(held=False), now=NOW)
    closing = reply_prompt(ReplyContext.of(screening, ()))
    assert "they don't have a driver's licence" in closing
    assert closing.endswith("Ask nothing.")

    reason = ClarificationReason.MISSING_SURNAME
    clarify = reply_prompt(
        ReplyContext.of(new_screening(), (ClarificationNeeded(Criterion.FULL_NAME, reason),))
    )
    assert "Not accepted: name (we need at least one surname too)" in clarify


@pytest.mark.parametrize("spoken", [True, False])
def test_a_name_heard_in_a_voice_message_is_spelled_back(*, spoken: bool) -> None:
    screening = new_screening()
    screening.record_answer(name("Samuel Spiers"), now=NOW)
    effects = (Accepted(Criterion.FULL_NAME, Confidence.HIGH, corrected=False),)

    prompt = reply_prompt(ReplyContext.of(screening, effects, spoken=spoken))

    assert ("spell it back exactly as recorded" in prompt) is spoken


def test_a_spoken_answer_other_than_a_name_is_not_spelled_back() -> None:
    screening = new_screening()
    screening.record_answer(licence(), now=NOW)
    effects = (Accepted(Criterion.DRIVERS_LICENCE, Confidence.HIGH, corrected=False),)
    prompt = reply_prompt(ReplyContext.of(screening, effects, spoken=True))
    assert "spell it back" not in prompt


@pytest.mark.parametrize(
    ("language", "country", "writes"),
    [
        (Language.SPANISH, Country.MEXICO, "Write in: Spanish as spoken in Mexico"),
        (Language.SPANISH, Country.SPAIN, "Write in: Spanish as spoken in Spain"),
        (Language.SPANISH, None, "Write in: Spanish that reads naturally in both Spain and Mexico"),
        (Language.ENGLISH, Country.MEXICO, "Write in: English\n"),
    ],
)
def test_replies_are_written_in_the_language_and_the_countrys_spanish(
    language: Language, country: Country | None, writes: str
) -> None:
    screening = Screening.start(new_screening().id, now=NOW, language=language, country=country)
    assert writes in reply_prompt(ReplyContext.of(screening, ()))


# ── summariser ───────────────────────────────────────────────────────────────────────────────


async def test_the_summariser_writes_from_the_answers_and_transcript() -> None:
    model = Scripted(text("Ana García tiene carnet y puede empezar pronto."))
    summary = await LlmScreeningSummariser(model.model).summarise(conversation("sí, tengo"))
    assert summary == "Ana García tiene carnet y puede empezar pronto."
    assert "name: Ana García" in model.prompt
    assert "Applicant: sí, tengo" in model.prompt


async def test_a_summary_outage_is_reported_as_agent_unavailable() -> None:
    with pytest.raises(AgentUnavailable):
        await LlmScreeningSummariser(Scripted(outage).model).summarise(conversation("sí"))


# ── wiring ───────────────────────────────────────────────────────────────────────────────────


def test_anthropic_models_get_low_effort_and_cached_instructions() -> None:
    anthropic = model_settings("anthropic:claude-haiku-5-5", effort="low", timeout=20)
    assert dict(anthropic) == {
        "max_tokens": MAX_TOKENS,
        "timeout": 20,
        "anthropic_effort": "low",
        "anthropic_cache_instructions": True,
    }
    other = model_settings("openai:gpt-6.1-terra", effort="low", timeout=20)
    assert dict(other) == {"max_tokens": MAX_TOKENS, "timeout": 20}


def test_a_fallback_provider_wraps_the_primary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    assert build_model("anthropic:claude-haiku-5-5").model_name == "claude-haiku-5-5"
    model = build_model("anthropic:claude-haiku-5-5", fallback="openai:gpt-6.1-terra")
    assert isinstance(model, FallbackModel)
    assert [m.model_name for m in model.models] == ["claude-haiku-5-5", "gpt-6.1-terra"]


def test_every_adapter_builds_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    settings = Settings(llm_reply_model="openai:gpt-6.1-terra")
    adapters = build_llm_adapters(settings)
    assert isinstance(adapters.extractor, LlmMessageExtractor)
    assert isinstance(adapters.reply_writer, LlmReplyWriter)
    assert isinstance(adapters.summariser, LlmScreeningSummariser)
