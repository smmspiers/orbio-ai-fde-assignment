"""``ReplyWriter`` with PydanticAI: LLM call 2 of each turn. Words what the code decided."""

import re

from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from sazon.screening.adapters.outbound.llm.prompts import LABELS, REPLY_INSTRUCTIONS, reply_prompt
from sazon.screening.adapters.outbound.llm.running import run
from sazon.screening.application.dto import ReplyContext
from sazon.screening.domain.criteria import Criterion
from sazon.screening.domain.flow import Close, ConfirmRecap
from sazon.shared_kernel.language import Language

MAX_CHARS = 320  # the process design asks for under ~300 characters
MAX_CHARS_RECAP = 280  # one sentence that sums up every answer
MAX_CHARS_CLOSE = 900  # a closing message may explain more
SYSTEM_NAME = re.compile(r"\b[a-z]+(?:_[a-z]+)+\b")  # start_date, full_time: never for applicants
# The prompt's English labels ("start date"), copied into a reply in another language. Not "name":
# too short to tell from an applicant's own words.
ENGLISH_LABEL = re.compile(
    r"\b(?:"
    + "|".join(re.escape(LABELS[c]) for c in Criterion if c is not Criterion.FULL_NAME)
    + r")\b",
    re.IGNORECASE,
)


class LlmReplyWriter:
    def __init__(self, model: Model | str, *, settings: ModelSettings | None = None) -> None:
        self._agent: Agent[ReplyContext, str] = Agent(
            model,
            name="reply",
            output_type=str,
            instructions=REPLY_INSTRUCTIONS,
            deps_type=ReplyContext,
            model_settings=settings,
            retries=2,
            defer_model_check=True,
        )
        self._agent.output_validator(check_reply)

    async def write(self, context: ReplyContext) -> str:
        return await run(self._agent, reply_prompt(context), deps=context)


def check_reply(ctx: RunContext[ReplyContext], reply: str) -> str:
    """The chat rules a model can drift from. A failure goes back to the model to fix."""
    reply = reply.strip()
    if not reply:
        msg = "The reply is empty."
        raise ModelRetry(msg)
    match ctx.deps.next_action:
        case ConfirmRecap():
            limit = MAX_CHARS_RECAP
        case Close():
            limit = MAX_CHARS_CLOSE
        case _:
            limit = MAX_CHARS
    if len(reply) > limit:
        msg = f"The reply is {len(reply)} characters; keep it under {limit}."
        raise ModelRetry(msg)
    if isinstance(ctx.deps.next_action, ConfirmRecap) and "\n" in reply:
        msg = "Write the recap as one sentence on one line, not a list."
        raise ModelRetry(msg)
    if reply.count("?") > 1:
        msg = "Ask at most one question per message."
        raise ModelRetry(msg)
    if (
        "**" in reply
        or "](" in reply
        or any(line.lstrip().startswith(("- ", "* ", "#")) for line in reply.splitlines())
    ):
        msg = "Write plain chat text: no Markdown, bullet points or links."
        raise ModelRetry(msg)
    if leaked := SYSTEM_NAME.search(reply):
        msg = f"'{leaked.group()}' is a system name; say it in plain words."
        raise ModelRetry(msg)
    if ctx.deps.language is Language.ENGLISH and any(mark in reply for mark in "¿¡"):
        msg = "The reply is in Spanish; write it in English."
        raise ModelRetry(msg)
    if ctx.deps.language is not Language.ENGLISH and (copied := ENGLISH_LABEL.search(reply)):
        msg = f"'{copied.group()}' is English; write the whole reply in the applicant's language."
        raise ModelRetry(msg)
    return reply
