"""Composition root: the only module that knows every concrete adapter.

It builds the outbound adapters and injects them into the use cases. The HTTP app (``main``)
and the eval runner both call ``build``, so they run exactly the same wiring.

**Without an LLM the app still starts.** If the models can't be built (no API key, or a model
name PydanticAI doesn't know), ``build`` logs why and leaves ``screening`` unset: the chat
routes answer 503, while the recruiter dashboard, analytics and the OpenAPI export, which
need no LLM, carry on working.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

from dbos import ScheduleInput
from pydantic_ai.exceptions import UserError
from sqlalchemy.ext.asyncio import AsyncEngine

from sazon.platform import durable_execution
from sazon.platform.db import Sessions, SqlUnitOfWork, make_engine, make_sessions
from sazon.platform.settings import Settings
from sazon.recruitment.adapters.inbound.http import RecruitmentUseCases
from sazon.recruitment.adapters.outbound.persistence.repository import SqlCandidateRepository
from sazon.recruitment.adapters.outbound.read_model.candidate_detail import (
    SqlCandidateDetailReadModel,
)
from sazon.recruitment.adapters.outbound.read_model.candidate_list import SqlCandidateListReadModel
from sazon.recruitment.adapters.outbound.read_model.pipeline_overview import (
    SqlPipelineOverviewReadModel,
)
from sazon.recruitment.application.ports.outbound import Clock
from sazon.recruitment.application.queries.get_candidate_detail import GetCandidateDetail
from sazon.recruitment.application.queries.get_pipeline_overview import GetPipelineOverview
from sazon.recruitment.application.queries.list_candidates import ListCandidates
from sazon.recruitment.application.use_cases.create_candidate import CreateCandidate
from sazon.recruitment.application.use_cases.erase_candidate import EraseCandidate
from sazon.recruitment.application.use_cases.recruiter_decisions import (
    AddRecruiterNote,
    HireCandidate,
    RejectCandidate,
    ScheduleInterview,
    ShortlistCandidate,
)
from sazon.screening.adapters.inbound import scheduler
from sazon.screening.adapters.inbound.http import ScreeningUseCases
from sazon.screening.adapters.outbound.candidate_pipeline import RecruitmentPipeline
from sazon.screening.adapters.outbound.knowledge import YamlKnowledgeBase
from sazon.screening.adapters.outbound.llm.models import LlmAdapters, build_llm_adapters
from sazon.screening.adapters.outbound.message_templates import YamlMessageTemplates
from sazon.screening.adapters.outbound.messaging import WebChatMessenger
from sazon.screening.adapters.outbound.persistence.repository import SqlScreeningRepository
from sazon.screening.adapters.outbound.read_model.conversation import SqlConversationReadModel
from sazon.screening.adapters.outbound.read_model.screening_stats import SqlScreeningStatsReadModel
from sazon.screening.adapters.outbound.service_areas import YamlServiceAreaDirectory
from sazon.screening.adapters.outbound.speech.parakeet import ParakeetSpeechToText
from sazon.screening.adapters.outbound.speech.piper import PiperTextToSpeech
from sazon.screening.adapters.outbound.system import SystemClock, Uuid7Ids
from sazon.screening.application.ports.inbound import GetScreeningStatsPort
from sazon.screening.application.ports.outbound import SpeechToText, TextToSpeech
from sazon.screening.application.queries.get_conversation import GetConversation
from sazon.screening.application.queries.get_screening_stats import GetScreeningStats
from sazon.screening.application.use_cases.erase_applicant_data import EraseApplicantData
from sazon.screening.application.use_cases.handle_applicant_message import (
    HandleApplicantMessage,
)
from sazon.screening.application.use_cases.handle_spoken_message import HandleSpokenMessage
from sazon.screening.application.use_cases.send_due_nudges import SendDueNudges
from sazon.screening.application.use_cases.speak_agent_message import SpeakAgentMessage
from sazon.screening.application.use_cases.start_screening import StartScreening

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Container:
    settings: Settings
    engine: AsyncEngine
    # DBOS cron schedules, applied at startup: the re-engagement sweep.
    schedules: list[ScheduleInput] = field(default_factory=list)
    # The applicant chat's use cases, for the HTTP adapter. None when the LLM can't be built
    # (see the module docstring); the chat routes answer 503 meanwhile.
    screening: ScreeningUseCases | None = None
    # The recruiter dashboard's use cases and query services, for the HTTP adapter.
    recruitment: RecruitmentUseCases | None = None
    # Screening analytics for the dashboard. Needs no LLM, so it is wired already.
    screening_stats: GetScreeningStatsPort | None = None


@dataclass(frozen=True, slots=True)
class Speech:
    """The speech models, when installed. Either half may be missing on its own."""

    to_text: SpeechToText | None = None
    from_text: TextToSpeech | None = None

    @classmethod
    def load(cls, settings: Settings) -> Speech:
        """Loads what's in ``settings.speech_models_dir``. Voice is optional: a missing or broken
        model is logged and that half of voice stays off; the chat works without it."""
        if not settings.voice:
            return cls()
        models = settings.speech_models_dir
        return cls(
            to_text=_optional(
                "speech-to-text", lambda: ParakeetSpeechToText(models / "parakeet-tdt-0.6b-v3")
            ),
            from_text=_optional("text-to-speech", lambda: PiperTextToSpeech(models / "piper")),
        )


def _optional[T](what: str, load: Callable[[], T]) -> T | None:
    try:
        return load()
    except Exception as error:  # any failure just leaves that half of voice off
        log.warning("voice %s disabled (run `pnpm models:fetch`): %s", what, error)
        return None


@dataclass(frozen=True, slots=True)
class ReferenceData:
    """The YAML-backed adapters, read once at startup: a broken file stops the app there rather
    than mid-conversation."""

    directory: YamlServiceAreaDirectory
    knowledge: YamlKnowledgeBase
    templates: YamlMessageTemplates

    @classmethod
    def load(cls, settings: Settings) -> ReferenceData:
        data = settings.data_dir
        return cls(
            directory=YamlServiceAreaDirectory.from_file(data / "service_areas.yaml"),
            knowledge=YamlKnowledgeBase.from_file(data / "faq.yaml"),
            templates=YamlMessageTemplates.from_file(
                data / "message_templates.yaml", privacy_url=settings.privacy_url
            ),
        )


def build(settings: Settings) -> Container:
    durable_execution.configure(settings)
    engine = make_engine(settings.database_url)
    sessions = make_sessions(engine)
    clock = SystemClock()
    data = ReferenceData.load(settings)
    nudges = nudges_on(sessions, data, clock)
    return Container(
        settings=settings,
        engine=engine,
        schedules=scheduler.schedules(nudges, cron=settings.nudge_sweep_schedule),
        screening=_screening_if_llm(sessions, settings, data, clock, Speech.load(settings)),
        recruitment=recruitment_on(sessions, clock),
        screening_stats=GetScreeningStats(stats=SqlScreeningStatsReadModel(sessions)),
    )


def _screening_if_llm(
    sessions: Sessions, settings: Settings, data: ReferenceData, clock: Clock, speech: Speech
) -> ScreeningUseCases | None:
    try:
        llm = build_llm_adapters(settings)
    except UserError as error:
        log.warning("applicant chat disabled, the LLM can't be built: %s", error)
        return None
    return screening_on(sessions, data, llm, clock, speech)


def screening_on(
    sessions: Sessions,
    data: ReferenceData,
    llm: LlmAdapters,
    clock: Clock,
    speech: Speech | None = None,
) -> ScreeningUseCases:
    """The applicant chat. Most writes change one screening and go straight to the repository;
    the unit of work is for the two that also write the candidate (qualifying, erasure)."""
    screenings = SqlScreeningRepository(sessions)
    candidates = candidate_pipeline_on(sessions, clock)
    uow = SqlUnitOfWork(sessions)
    speech = speech or Speech()
    handle_message = HandleApplicantMessage(
        screenings=screenings,
        candidates=candidates,
        uow=uow,
        clock=clock,
        extractor=llm.extractor,
        reply_writer=llm.reply_writer,
        summariser=llm.summariser,
        directory=data.directory,
        knowledge=data.knowledge,
        templates=data.templates,
    )
    return ScreeningUseCases(
        start=StartScreening(
            screenings=screenings, clock=clock, ids=Uuid7Ids(), templates=data.templates
        ),
        handle_message=handle_message,
        erase=EraseApplicantData(
            screenings=screenings, candidates=candidates, uow=uow, clock=clock
        ),
        conversation=GetConversation(conversations=SqlConversationReadModel(sessions)),
        spoken_message=(
            HandleSpokenMessage(speech_to_text=speech.to_text, messages=handle_message)
            if speech.to_text
            else None
        ),
        speak=(
            SpeakAgentMessage(screenings=screenings, text_to_speech=speech.from_text)
            if speech.from_text
            else None
        ),
    )


def nudges_on(sessions: Sessions, data: ReferenceData, clock: Clock) -> SendDueNudges:
    """The re-engagement sweep. It needs no LLM: nudges are fixed templates."""
    return SendDueNudges(
        screenings=SqlScreeningRepository(sessions),
        clock=clock,
        directory=data.directory,
        templates=data.templates,
        messenger=WebChatMessenger(),
    )


def recruitment_on(sessions: Sessions, clock: Clock) -> RecruitmentUseCases:
    """The recruiter's side: each decision changes one candidate, in its own transaction."""
    candidates = SqlCandidateRepository(sessions)
    return RecruitmentUseCases(
        list_candidates=ListCandidates(candidates=SqlCandidateListReadModel(sessions)),
        get_candidate=GetCandidateDetail(details=SqlCandidateDetailReadModel(sessions)),
        get_overview=GetPipelineOverview(overview=SqlPipelineOverviewReadModel(sessions)),
        shortlist=ShortlistCandidate(candidates=candidates, clock=clock),
        schedule_interview=ScheduleInterview(candidates=candidates, clock=clock),
        hire=HireCandidate(candidates=candidates, clock=clock),
        reject=RejectCandidate(candidates=candidates, clock=clock),
        add_note=AddRecruiterNote(candidates=candidates, clock=clock),
    )


def candidate_pipeline_on(sessions: Sessions, clock: Clock) -> RecruitmentPipeline:
    """Screening's ``CandidatePipeline``: Recruitment's own use cases and repository. Called
    inside Screening's unit of work, the repository joins its transaction, so qualifying an
    applicant and creating their candidate (or erasing both) is all or nothing."""
    candidates = SqlCandidateRepository(sessions)
    return RecruitmentPipeline(
        create=CreateCandidate(candidates=candidates),
        erase=EraseCandidate(candidates=candidates, clock=clock),
    )
