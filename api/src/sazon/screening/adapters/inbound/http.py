"""HTTP inbound adapter: the applicant chat, and the recruiters' screening analytics.

The routes depend on the inbound ports only. The composition root puts the wired use cases on
``app.state.screening`` (a ``ScreeningUseCases``); each request picks them up from there, so the
router itself is static and always appears in the OpenAPI schema that the web client is
generated from.

Analytics has its own router and its own entry on ``app.state`` (``screening_stats``): it needs
no LLM, so it is wired even while the chat isn't.

The handlers are ``async``: the use cases await the database and the LLM, so a turn waiting on
the model holds no thread.
"""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.alias_generators import to_camel

from sazon.screening.application.dto import (
    AgentReplyResult,
    ApplicantMessage,
    SpeechRequest,
    SpokenMessage,
    StartScreeningRequest,
)
from sazon.screening.application.errors import (
    ConcurrentUpdate,
    NotAnAgentMessage,
    NothingHeard,
    ScreeningNotFound,
    UnreadableAudio,
)
from sazon.screening.application.ports.inbound import (
    EraseApplicantDataPort,
    GetConversationPort,
    GetScreeningStatsPort,
    HandleApplicantMessagePort,
    HandleSpokenMessagePort,
    SpeakAgentMessagePort,
    StartScreeningPort,
)
from sazon.screening.application.queries.views import (
    ConversationView,
    ScreeningStatsView,
    StatsPeriod,
)
from sazon.screening.domain.criteria import Stage
from sazon.screening.domain.errors import ScreeningClosed
from sazon.screening.domain.outcome import (
    DisqualificationReason,
    EscalationReason,
    OutcomeKind,
)
from sazon.screening.domain.screening import Role
from sazon.screening.domain.values import Country
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language

MAX_MESSAGE_CHARS = 2000
NO_WORDS_HEARD = "no words heard"
MAX_VOICE_BYTES = 6 * 1024 * 1024  # a minute of 48 kHz mono 16-bit audio, with room to spare


@dataclass(frozen=True, slots=True)
class ScreeningUseCases:
    """What this adapter needs from the application, as ports."""

    start: StartScreeningPort
    handle_message: HandleApplicantMessagePort
    erase: EraseApplicantDataPort
    conversation: GetConversationPort
    # Voice, when the speech models are installed (pnpm models:fetch); None otherwise.
    spoken_message: HandleSpokenMessagePort | None = None
    speak: SpeakAgentMessagePort | None = None


# ── schemas: the public API contract (camelCase on the wire) ─────────────────────────────────


class _Schema(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class StartScreeningBody(_Schema):
    language: Language = Language.SPANISH
    country: Country | None = Field(
        default=None,
        description="Where the applicant probably is (the ad's country, or the browser's "
        "locale), for Sofía's voice and Spanish until they say where they are. Independent of "
        "the language: an English speaker may be in either country.",
    )


class ApplicantMessageBody(_Schema):
    text: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class ScreeningTurn(_Schema):
    """The agent's message, and where the screening now stands."""

    screening_id: UUID
    reply: str
    stage: Stage
    outcome: OutcomeKind | None = Field(description="Set once the screening has ended.")
    erased: bool = Field(description="The applicant confirmed erasure: their data is gone.")

    @classmethod
    def of(cls, result: AgentReplyResult) -> ScreeningTurn:
        return cls(
            screening_id=result.screening_id,
            reply=result.reply,
            stage=result.stage,
            outcome=result.outcome,
            erased=result.erased,
        )


class SpokenTurn(_Schema):
    """A voice message's turn: what was heard, and the agent's reply."""

    transcript: str = Field(description="The applicant's words as heard; shown in the chat.")
    turn: ScreeningTurn


class VoiceSupport(_Schema):
    speech_to_text: bool = Field(description="Voice messages can be sent.")
    text_to_speech: bool = Field(description="The agent's messages can be listened to.")


class ConversationMessage(_Schema):
    role: Role
    text: str
    sent_at: datetime


class Conversation(_Schema):
    """The chat so far, nudges included, and where the screening stands."""

    screening_id: UUID
    stage: Stage
    outcome: OutcomeKind | None = Field(description="Set once the screening has ended.")
    language: Language
    country: Country | None = Field(description="Spain or Mexico, when known or guessed.")
    messages: list[ConversationMessage]

    @classmethod
    def of(cls, view: ConversationView) -> Conversation:
        return cls(
            screening_id=view.screening_id,
            stage=view.stage,
            outcome=view.outcome,
            language=view.language,
            country=view.country,
            messages=[
                ConversationMessage(role=m.role, text=m.text, sent_at=m.sent_at)
                for m in view.messages
            ],
        )


# ── routes ───────────────────────────────────────────────────────────────────────────────────


def use_cases(request: Request) -> ScreeningUseCases:
    wired: ScreeningUseCases | None = getattr(request.app.state, "screening", None)
    if wired is None:
        detail = "the applicant chat is unavailable: no LLM is configured"
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail)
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
    result = await screening.start.execute(
        StartScreeningRequest(language=body.language, country=body.country)
    )
    return ScreeningTurn.of(result)


@router.get("/{screening_id}", operation_id="getConversation", responses={**NOT_FOUND})
async def get_conversation(screening_id: UUID, screening: UseCases) -> Conversation:
    """The chat so far: for reopening the page, and for the nudges sent while the applicant was
    away. The screening id is unguessable and only ever given to that applicant."""
    try:
        return Conversation.of(await screening.conversation.execute(ScreeningId(screening_id)))
    except ScreeningNotFound as missing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "screening not found") from missing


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


@router.post(
    "/{screening_id}/voice-messages",
    operation_id="sendVoiceMessage",
    responses={
        **NOT_FOUND,
        **CONFLICT,
        status.HTTP_413_CONTENT_TOO_LARGE: {"description": "Longer than a minute."},
        status.HTTP_422_UNPROCESSABLE_CONTENT: {
            "description": "Not a mono 16-bit WAV at 8 to 48 kHz, or no words could be heard."
        },
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Voice isn't installed."},
    },
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"audio/wav": {"schema": {"type": "string", "format": "binary"}}},
        }
    },
)
async def send_voice_message(
    screening_id: UUID, request: Request, screening: UseCases
) -> SpokenTurn:
    """A voice message in (a mono 16-bit WAV, 8 to 48 kHz; the chat sends 16 kHz); what was
    heard and the agent's reply out."""
    if screening.spoken_message is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "voice isn't installed")
    wav = await request.body()
    if len(wav) > MAX_VOICE_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "voice messages are up to 1 min")
    try:
        result = await screening.spoken_message.execute(
            SpokenMessage(ScreeningId(screening_id), wav)
        )
    except UnreadableAudio as bad:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"unreadable audio: {bad}"
        ) from bad
    except NothingHeard as silent:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, NO_WORDS_HEARD) from silent
    except ScreeningNotFound as missing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "screening not found") from missing
    except ScreeningClosed as closed:
        raise HTTPException(status.HTTP_409_CONFLICT, "the screening has ended") from closed
    except ConcurrentUpdate as raced:
        detail = "the screening changed while replying; send the message again"
        raise HTTPException(status.HTTP_409_CONFLICT, detail) from raced
    return SpokenTurn(transcript=result.transcript, turn=ScreeningTurn.of(result.turn))


@router.get(
    "/{screening_id}/messages/{position}/speech",
    operation_id="getMessageSpeech",
    response_class=Response,
    responses={
        status.HTTP_200_OK: {"content": {"audio/wav": {}}, "description": "The message, spoken."},
        status.HTTP_404_NOT_FOUND: {"description": "No such screening, or no agent message there."},
        status.HTTP_503_SERVICE_UNAVAILABLE: {"description": "Voice isn't installed."},
    },
)
async def get_message_speech(screening_id: UUID, position: int, screening: UseCases) -> Response:
    """One of the agent's messages read aloud, by its position in the conversation."""
    if screening.speak is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "voice isn't installed")
    try:
        wav = await screening.speak.execute(SpeechRequest(ScreeningId(screening_id), position))
    except (ScreeningNotFound, NotAnAgentMessage) as missing:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such agent message") from missing
    return Response(
        wav, media_type="audio/wav", headers={"Cache-Control": "private, max-age=86400"}
    )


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


# ── voice support ────────────────────────────────────────────────────────────────────────

voice_router = APIRouter(prefix="/voice", tags=["screening"])


@voice_router.get("", operation_id="getVoiceSupport")
async def get_voice_support(request: Request) -> VoiceSupport:
    """Whether the chat can offer voice: the speech models are optional (pnpm models:fetch)."""
    wired: ScreeningUseCases | None = getattr(request.app.state, "screening", None)
    return VoiceSupport(
        speech_to_text=wired is not None and wired.spoken_message is not None,
        text_to_speech=wired is not None and wired.speak is not None,
    )


# ── analytics ────────────────────────────────────────────────────────────────────────────────


class StatsParams(_Schema):
    started_from: date | None = Field(default=None, description="UTC day, inclusive.")
    started_to: date | None = Field(default=None, description="UTC day, inclusive.")

    @model_validator(mode="after")
    def _ordered(self) -> StatsParams:
        if self.started_from and self.started_to and self.started_from > self.started_to:
            msg = "startedTo is before startedFrom"
            raise ValueError(msg)
        return self


class StageDropOff(_Schema):
    stage: Stage
    abandoned: int
    opted_out: int


class CityOutcomes(_Schema):
    city: str | None = Field(description="None: no city given, or the data was erased.")
    started: int
    qualified: int
    disqualified: int


class DurationStats(_Schema):
    median_minutes: float
    p90_minutes: float


class ScreeningStats(_Schema):
    """Screenings started in the period. Rates are fractions from 0 to 1, or None with no data."""

    started_from: date | None
    started_to: date | None
    started: int
    in_progress: int
    outcomes: dict[OutcomeKind, int]
    completion_rate: float | None = Field(description="Qualified or disqualified / ended.")
    qualification_rate: float | None = Field(description="Qualified / decided.")
    drop_off: list[StageDropOff] = Field(description="Every stage, in screening order.")
    disqualification_reasons: dict[DisqualificationReason, int]
    escalation_reasons: dict[EscalationReason, int]
    by_city: list[CityOutcomes]
    time_to_decision: DurationStats | None
    nudged: int
    nudge_recovery_rate: float | None = Field(
        description="Nudged screenings that still reached a decision."
    )

    @classmethod
    def of(cls, view: ScreeningStatsView) -> ScreeningStats:
        duration = view.time_to_decision
        return cls(
            started_from=view.period.started_from,
            started_to=view.period.started_to,
            started=view.started,
            in_progress=view.in_progress,
            outcomes=dict(view.outcomes),
            completion_rate=view.completion_rate,
            qualification_rate=view.qualification_rate,
            drop_off=[
                StageDropOff(stage=d.stage, abandoned=d.abandoned, opted_out=d.opted_out)
                for d in view.drop_off
            ],
            disqualification_reasons=dict(view.disqualification_reasons),
            escalation_reasons=dict(view.escalation_reasons),
            by_city=[
                CityOutcomes(
                    city=c.city,
                    started=c.started,
                    qualified=c.qualified,
                    disqualified=c.disqualified,
                )
                for c in view.by_city
            ],
            time_to_decision=None
            if duration is None
            else DurationStats(
                median_minutes=duration.median_minutes, p90_minutes=duration.p90_minutes
            ),
            nudged=view.nudged,
            nudge_recovery_rate=view.nudge_recovery_rate,
        )


def stats_query(request: Request) -> GetScreeningStatsPort:
    wired: GetScreeningStatsPort | None = getattr(request.app.state, "screening_stats", None)
    if wired is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "analytics is not configured")
    return wired


analytics_router = APIRouter(prefix="/analytics", tags=["analytics"])


@analytics_router.get("/screenings", operation_id="getScreeningStats")
async def get_screening_stats(
    params: Annotated[StatsParams, Query()],
    stats: Annotated[GetScreeningStatsPort, Depends(stats_query)],
) -> ScreeningStats:
    """Completion rate, drop-off by stage, time to a decision, outcomes by city, nudges."""
    period = StatsPeriod(started_from=params.started_from, started_to=params.started_to)
    return ScreeningStats.of(await stats.execute(period))
