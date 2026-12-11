"""``MessageExtractor`` with PydanticAI: LLM call 1 of each turn. Reads, never decides."""

from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from sazon.screening.adapters.outbound.llm.prompts import (
    EXTRACTION_INSTRUCTIONS,
    extraction_prompt,
)
from sazon.screening.adapters.outbound.llm.running import normalise, run
from sazon.screening.adapters.outbound.llm.schemas import MessageReading, Quoted
from sazon.screening.application.dto import (
    AvailabilityProposal,
    ExperienceProposal,
    Extraction,
    ExtractionContext,
    LicenceProposal,
    LocationProposal,
    NameProposal,
    PlatformsProposal,
    Proposal,
    ProposedAnswer,
    ScheduleProposal,
    StartDateProposal,
)
from sazon.screening.domain.values import Confidence
from sazon.shared_kernel.language import Language

type ExtractionAgent = Agent[ExtractionContext, MessageReading]


class LlmMessageExtractor:
    def __init__(self, model: Model | str, *, settings: ModelSettings | None = None) -> None:
        self._agent: ExtractionAgent = Agent(
            model,
            name="extraction",
            output_type=MessageReading,
            instructions=EXTRACTION_INSTRUCTIONS,
            deps_type=ExtractionContext,
            model_settings=settings,
            retries=2,
            defer_model_check=True,
        )
        self._agent.output_validator(_quotes_are_verbatim)

    async def extract(self, context: ExtractionContext) -> Extraction:
        reading = await run(self._agent, extraction_prompt(context), deps=context)
        return to_extraction(reading)


# Mixed or unclear: no language of its own, so the conversation keeps the one it has.
WRITTEN_IN = {
    "spanish": Language.SPANISH,
    "english": Language.ENGLISH,
    "mixed": None,
    "unclear": None,
}


def _quotes_are_verbatim(
    ctx: RunContext[ExtractionContext], reading: MessageReading
) -> MessageReading:
    """A quote the applicant never wrote would mislead the recruiter: send it back. The name
    is copied as written too, which also catches a value garbled by broken output."""
    message = normalise(ctx.deps.applicant_message)
    for name, answer in reading.answers:
        if answer is not None and normalise(answer.quote) not in message:
            msg = f"The quote for {name} is not in the latest message. Copy their exact words."
            raise ModelRetry(msg)
    name = reading.answers.full_name
    if name is not None and normalise(name.value) not in message:
        msg = "The full name must be written exactly as it appears in the latest message."
        raise ModelRetry(msg)
    return reading


def to_extraction(reading: MessageReading) -> Extraction:
    found = reading.answers
    answers: list[ProposedAnswer] = []
    if found.full_name:
        answers.append(_proposed(NameProposal(found.full_name.value), found.full_name))
    if found.drivers_licence:
        licence = found.drivers_licence
        answers.append(_proposed(LicenceProposal(held=licence.value), licence))
    if found.place:
        answers.append(_proposed(LocationProposal(found.place.value), found.place))
    if found.availability:
        options = frozenset(found.availability.value)
        answers.append(_proposed(AvailabilityProposal(options), found.availability))
    if found.schedule:
        shifts = frozenset(found.schedule.value)
        answers.append(_proposed(ScheduleProposal(shifts), found.schedule))
    if found.experience:
        years, platforms = found.experience.value.years, found.experience.value.platforms
        apps = None if platforms is None else tuple(platforms)
        answers.append(_proposed(ExperienceProposal(years, apps), found.experience))
    if found.start_date:
        answers.append(_proposed(StartDateProposal(found.start_date.value), found.start_date))

    return Extraction(
        written_in=WRITTEN_IN[reading.written_in],
        asks_for_language=reading.asks_for_language,
        gives_consent={"accepts": True, "declines": False, None: None}[reading.consent],
        answers=tuple(answers),
        platforms=None
        if found.platforms is None
        else PlatformsProposal(tuple(found.platforms.value), found.platforms.quote),
        not_understood=tuple(reading.not_understood),
        confirms_recap=reading.confirms_recap,
        question=reading.question,
        wants_human=reading.wants_human,
        wants_to_stop=reading.wants_to_stop,
        wants_data_deleted=reading.wants_data_deleted,
        abusive=reading.abusive,
    )


def _proposed(proposal: Proposal, quoted: Quoted) -> ProposedAnswer:
    confidence = Confidence.LOW if quoted.unsure else Confidence.HIGH
    return ProposedAnswer(proposal, quoted.quote, confidence)
