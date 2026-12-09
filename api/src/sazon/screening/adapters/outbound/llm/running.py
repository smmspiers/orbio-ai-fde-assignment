"""Running an agent behind a port: every way a model can fail becomes ``AgentUnavailable``.

That covers provider outages, timeouts, usage limits, and output that still fails validation
after the agent's retries. The use case then keeps only the applicant's message and sends a
fixed "please send that again" reply. Configuration mistakes (``UserError``, e.g. no API key)
are not caught: they should fail loudly, not look like an outage.
"""

import logging
import re

from pydantic_ai import Agent, AgentRunError, FallbackExceptionGroup

from sazon.screening.application.errors import AgentUnavailable

log = logging.getLogger(__name__)


async def run[Deps, Output](agent: Agent[Deps, Output], prompt: str, *, deps: Deps) -> Output:
    try:
        return (await agent.run(prompt, deps=deps)).output
    except (AgentRunError, FallbackExceptionGroup) as failure:
        log.warning("%s agent failed: %r", agent.name, failure)
        raise AgentUnavailable(str(failure)) from failure


def normalise(text: str) -> str:
    """For comparing quotes: case, spacing and surrounding punctuation don't matter."""
    return " ".join(re.sub(r"[¿?¡!.,;:\"'«»“”]", " ", text).casefold().split())
