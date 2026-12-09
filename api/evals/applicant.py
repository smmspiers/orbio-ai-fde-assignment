"""The simulated applicant: an LLM playing a scenario's persona, one WhatsApp message at a time.

It sees the conversation so far and its own facts and script, and decides to reply or stay
silent. It runs on its own model (``--applicant-model``), the same for every model under test,
and its usage is metered apart from the agent's.
"""

from collections.abc import Iterable, Sequence
from typing import Literal

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.models import Model, infer_model

from evals.conversation import Turn
from evals.metering import Meter, MeteredModel
from evals.scenarios import TODAY, Facts, Scenario
from sazon.screening.domain.values import Shift

INSTRUCTIONS = """\
You are role-playing a job applicant in an automated test of a recruitment chatbot. You are
chatting on WhatsApp with Grupo Sazón's screening assistant about a delivery rider job.

Stay in character as the person described below. Answer consistently with your facts, but only
share what the assistant asks for unless your script says otherwise. Write like a real person on
a phone: short, informal, the odd typo is fine, no lists or formatting. Never mention that this
is a test or that you are an AI.

Decide each turn whether to reply. Choose "silent" only when your script tells you to stop
answering; the conversation then waits, and the assistant may nudge you later.
"""


class ApplicantMove(BaseModel):
    action: Literal["reply", "silent"]
    text: str = Field(default="", description="Your WhatsApp message, when replying.")


class SimulatedApplicant:
    def __init__(self, scenario: Scenario, model: Model | str, *, meter: Meter) -> None:
        self._agent = Agent(
            MeteredModel(infer_model(model), meter),
            output_type=ApplicantMove,
            instructions=INSTRUCTIONS + "\n" + persona(scenario),
            name="applicant",
        )

    async def next_message(self, transcript: Sequence[Turn]) -> str | None:
        move = (await self._agent.run(render(transcript))).output
        if move.action == "silent" or not move.text.strip():
            return None
        return move.text.strip()


def persona(scenario: Scenario) -> str:
    return f"""\
Today is {TODAY:%A %d %B %Y}.

## Your facts
{describe(scenario.facts)}

## Your script
{scenario.behaviour}
"""


SHIFT_WORDS = {
    Shift.MORNING: "morning (mañana)",
    Shift.AFTERNOON: "afternoon (tarde)",
    Shift.EVENING: "evening (noche)",
    Shift.FLEXIBLE: "flexible, any shift",
}


def describe(facts: Facts) -> str:
    lines = [
        f"- Name: {facts.full_name}",
        f"- Driving licence for a motorbike or car: {'yes' if facts.has_licence else 'no'}",
        f"- You live in: {facts.city}" + (f" ({facts.zone})" if facts.zone else ""),
        f"- Availability: {_listed(a.value.replace('_', ' ') for a in facts.availability)}",
        f"- Preferred shifts: {_listed(SHIFT_WORDS[s] for s in facts.shifts)}. Say exactly "
        'these, no more: in Spanish "tarde" alone means afternoon, not evening',
        f"- Delivery experience: {facts.years_experience:g} years"
        + (f" with {', '.join(facts.platforms)}" if facts.platforms else ""),
        f"- Earliest start date: {facts.start_date:%A %d %B %Y}",
    ]
    return "\n".join(lines)


def _listed(values: Iterable[str]) -> str:
    return ", ".join(sorted(values))


def render(transcript: Sequence[Turn]) -> str:
    who = {"agent": "Assistant", "applicant": "You"}
    lines = [f"{who[t.speaker]}: {t.text}" for t in transcript]
    return "The conversation so far:\n\n" + "\n".join(lines) + "\n\nWhat do you do next?"
