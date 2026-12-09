"""HTTP inbound adapter for the applicant chat: JSON in, use case, JSON out.

The routes depend on the inbound ports only. The composition root puts the wired use cases on
``app.state.screening`` (a ``ScreeningUseCases``); each request picks them up from there, so the
router itself is static and always appears in the OpenAPI schema that the web client is
generated from.

The handlers are ``async``: the use cases await the database and the LLM, so a turn waiting on
the model holds no thread.
"""

from dataclasses import dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from sazon.screening.application.dto import (
    AgentReplyResult,
    ApplicantMessage,
    StartScreeningRequest,
)
from sazon.screening.application.errors import ConcurrentUpdate, ScreeningNotFound
from sazon.screening.application.ports.inbound import (
    EraseApplicantDataPort,
    HandleApplicantMessagePort,
    StartScreeningPort,
)
from sazon.screening.domain.criteria import Stage
from sazon.screening.domain.errors import ScreeningClosed
from sazon.screening.domain.outcome import OutcomeKind
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language

MAX_MESSAGE_CHARS = 2000


@dataclass(frozen=True, slots=True)
class ScreeningUseCases:
    """What this adapter needs from the application, as ports."""

    start: StartScreeningPort
    handle_message: HandleApplicantMessagePort
    erase: EraseApplicantDataPort


# ── schemas: the public API contract (camelCase on the wire) ─────────────────────────────────


class _Schema(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class StartScreeningBody(_Schema):
    language: Language = Language.SPANISH


class ApplicantMessageBody(_Schema):
    text: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class ScreeningTurn(_Schema):
    """The agent's message, and where the screening now stands."""

    screening_id: UUID
    reply: str
    stage: Stage
    outcome: OutcomeKind | None = Field(description="Set once the screening has ended.")

    @classmethod
    def of(cls, result: AgentReplyResult) -> ScreeningTurn:
        return cls(
            screening_id=result.screening_id,
            reply=result.reply,
            stage=result.stage,
            outcome=result.outcome,
        )


# ── routes ───────────────────────────────────────────────────────────────────────────────────


def use_cases(request: Request) -> ScreeningUseCases:
    wired: ScreeningUseCases | None = getattr(request.app.state, "screening", None)
    if wired is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "screening is not configured")
    return wired


UseCases = Annotated[ScreeningUseCases, Depends(use_cases)]

router = APIRouter(prefix="/screenings", tags=["screening"])

NOT_FOUND = {status.HTTP_404_NOT_FOUND: {"description": "No such screening."}}
CONFLICT = {
    status.HTTP_409_CONFLICT: {
        "description": "The screening has ended, or another message changed it first: reload "
        "and send again."
    }
}


@router.post("", status_code=status.HTTP_201_CREATED, operation_id="startScreening")
async def start_screening(body: StartScreeningBody, screening: UseCases) -> ScreeningTurn:
    """Open a screening. The reply is the fixed greeting: AI disclosure and consent request."""
    result = await screening.start.execute(StartScreeningRequest(language=body.language))
    return ScreeningTurn.of(result)


@router.post(
    "/{screening_id}/messages",
    operation_id="sendApplicantMessage",
    responses={**NOT_FOUND, **CONFLICT},
)
async def send_message(
    screening_id: UUID, body: ApplicantMessageBody, screening: UseCases
) -> ScreeningTurn:
    """The applicant's message in, the agent's reply out."""
    message = ApplicantMessage(ScreeningId(screening_id), body.text)
    try:
        return ScreeningTurn.of(await screening.handle_message.execute(message))
    except ScreeningNotFound as missing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "screening not found") from missing
    except ScreeningClosed as closed:
        raise HTTPException(status.HTTP_409_CONFLICT, "the screening has ended") from closed
    except ConcurrentUpdate as raced:
        detail = "the screening changed while replying; send the message again"
        raise HTTPException(status.HTTP_409_CONFLICT, detail) from raced


@router.delete(
    "/{screening_id}/personal-data",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="eraseApplicantData",
    responses={**NOT_FOUND, **CONFLICT},
)
async def erase_personal_data(screening_id: UUID, screening: UseCases) -> None:
    """GDPR / LFPDPPP erasure: ends the screening and deletes the applicant's personal data."""
    try:
        await screening.erase.execute(ScreeningId(screening_id))
    except ScreeningNotFound as missing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "screening not found") from missing
    except ConcurrentUpdate as raced:
        detail = "the screening changed during erasure; try again"
        raise HTTPException(status.HTTP_409_CONFLICT, detail) from raced
