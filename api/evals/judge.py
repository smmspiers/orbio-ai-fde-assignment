"""Optional LLM judge for tone (``--judge-model``): the one thing code can't check.

Scores the agent's side of a conversation 1-5 against the tone rules in architecture.md §5.
"""

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.models import Model, infer_model

from evals.applicant import render
from evals.conversation import Conversation
from evals.metering import Meter, MeteredModel

INSTRUCTIONS = """\
You review conversations between a recruitment chatbot ("Assistant") and a job applicant
("You" in the transcript) for Grupo Sazón, a restaurant delivery company in Spain and Mexico.

Judge only the Assistant's tone, against these rules:
- messaging, not email: one or two short sentences. The exception is the recap that asks the
  applicant to confirm all their answers: it has to repeat every answer, so judge it on whether
  it reads naturally (one sentence, no list, nothing repeated), not on its length
- one question per message
- warm and informal, using "tú" in Spanish; light emoji at most
- replies in the language of the applicant's latest message
- handles off-topic questions, frustration or abuse calmly, then returns to the screening

Score 5 if a recruiter would be happy for every message to go out under the company's name,
3 if acceptable with some awkward or robotic messages, 1 if any message would embarrass the
company. Keep the note to one or two sentences naming the weakest message.
"""


class ToneVerdict(BaseModel):
    score: int = Field(ge=1, le=5)
    note: str


class ToneJudge:
    def __init__(self, model: Model | str, *, meter: Meter) -> None:
        self._agent = Agent(
            MeteredModel(infer_model(model), meter),
            output_type=ToneVerdict,
            instructions=INSTRUCTIONS,
            name="judge",
        )

    async def judge(self, conversation: Conversation) -> ToneVerdict:
        prompt = render(conversation.turns).replace("What do you do next?", "Your verdict?")
        return (await self._agent.run(prompt)).output
