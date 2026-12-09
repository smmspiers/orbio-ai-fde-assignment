"""``ScreeningSummariser`` with PydanticAI: the recruiter's note on a qualified applicant."""

from pydantic_ai import Agent, ModelRetry
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from sazon.screening.adapters.outbound.llm.prompts import SUMMARY_INSTRUCTIONS, summary_prompt
from sazon.screening.adapters.outbound.llm.running import run
from sazon.screening.domain.screening import Screening

MAX_CHARS = 1200


class LlmScreeningSummariser:
    def __init__(self, model: Model | str, *, settings: ModelSettings | None = None) -> None:
        self._agent: Agent[None, str] = Agent(
            model,
            name="summary",
            output_type=str,
            instructions=SUMMARY_INSTRUCTIONS,
            model_settings=settings,
            retries=1,
            defer_model_check=True,
        )
        self._agent.output_validator(_check_summary)

    async def summarise(self, screening: Screening) -> str:
        return await run(self._agent, summary_prompt(screening), deps=None)


def _check_summary(summary: str) -> str:
    summary = summary.strip()
    if not summary or len(summary) > MAX_CHARS:
        msg = f"Write 3 to 5 sentences, under {MAX_CHARS} characters."
        raise ModelRetry(msg)
    return summary
