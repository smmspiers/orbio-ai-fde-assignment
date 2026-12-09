"""Plays one scenario: the applicant and the agent take turns until the screening ends.

When the applicant goes quiet, the clock moves forward an hour at a time and the real nudge
sweep runs, until a nudge arrives (the applicant gets another chance) or the screening is
abandoned.
"""

import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Protocol

from evals.wiring import EvalChat
from sazon.screening.application.dto import ApplicantMessage, StartScreeningRequest
from sazon.screening.domain.outcome import OutcomeKind
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language

MAX_APPLICANT_MOVES = 24
THINKING_TIME = timedelta(seconds=40)  # between the agent's message and the applicant's reply
MAX_SILENCE = timedelta(days=4)

type Speaker = Literal["agent", "applicant"]
type Kind = Literal["greeting", "reply", "nudge", "message"]


@dataclass(frozen=True, slots=True)
class Turn:
    speaker: Speaker
    kind: Kind
    text: str
    at: datetime
    latency_s: float | None = None  # the agent's time to answer, for replies
    language: Language | None = None  # the screening's language after this reply


class Applicant(Protocol):
    async def next_message(self, transcript: Sequence[Turn]) -> str | None:
        """The applicant's next message, or None to stay silent."""
        ...


@dataclass
class Conversation:
    screening_id: ScreeningId
    turns: list[Turn] = field(default_factory=list)
    outcome: OutcomeKind | None = None
    ended: Literal["closed", "too_long", "silence", "error"] = "closed"
    error: str | None = None

    @property
    def applicant_messages(self) -> int:
        return sum(t.speaker == "applicant" for t in self.turns)

    @property
    def reply_latencies(self) -> list[float]:
        return [t.latency_s for t in self.turns if t.latency_s is not None]


async def play(chat: EvalChat, applicant: Applicant) -> Conversation:
    started = await chat.use_cases.start.execute(StartScreeningRequest())
    conversation = Conversation(started.screening_id)
    conversation.turns.append(Turn("agent", "greeting", started.reply, chat.clock.now()))
    try:
        await _play(chat, applicant, conversation)
    except Exception as error:
        conversation.ended, conversation.error = "error", f"{type(error).__name__}: {error}"
    return conversation


async def _play(chat: EvalChat, applicant: Applicant, conversation: Conversation) -> None:
    for _ in range(MAX_APPLICANT_MOVES):
        text = await applicant.next_message(conversation.turns)
        if text is None:
            if not await _wait_for_nudge(chat, conversation):
                return
            continue
        chat.clock.advance(THINKING_TIME)
        conversation.turns.append(Turn("applicant", "message", text, chat.clock.now()))
        began = time.perf_counter()
        result = await chat.use_cases.handle_message.execute(
            ApplicantMessage(conversation.screening_id, text)
        )
        latency = time.perf_counter() - began
        language = (await chat.screening(conversation.screening_id)).language
        conversation.turns.append(
            Turn("agent", "reply", result.reply, chat.clock.now(), latency, language)
        )
        if result.outcome is not None:
            conversation.outcome = result.outcome
            return
    conversation.ended = "too_long"


async def _wait_for_nudge(chat: EvalChat, conversation: Conversation) -> bool:
    """True if a nudge arrived (the applicant may answer it); False once the screening ends."""
    sent_before = len(chat.messenger.sent)
    waited = timedelta()
    while waited < MAX_SILENCE:
        chat.clock.advance(timedelta(hours=1))
        waited += timedelta(hours=1)
        await chat.nudges.execute()
        if len(chat.messenger.sent) > sent_before:
            _, text = chat.messenger.sent[-1]
            conversation.turns.append(Turn("agent", "nudge", text, chat.clock.now()))
            return True
        outcome = (await chat.screening(conversation.screening_id)).outcome
        if outcome is not None:
            conversation.outcome = outcome.kind
            return False
    conversation.ended = "silence"
    return False
