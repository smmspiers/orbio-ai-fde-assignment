"""Composition root: the only module that knows every concrete adapter.

It builds the outbound adapters and injects them into the use cases. The HTTP app (``main``),
the CLI chat and the eval runner all call ``build`` so they run exactly the same wiring.
Use cases and adapters are added here as they are implemented.
"""

from dataclasses import dataclass, field

from dbos import ScheduleInput
from sqlalchemy.ext.asyncio import AsyncEngine

from sazon.platform import durable_execution
from sazon.platform.db import Sessions, make_engine, make_sessions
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
from sazon.screening.adapters.inbound.http import ScreeningUseCases
from sazon.screening.adapters.outbound.candidate_pipeline import RecruitmentPipeline
from sazon.screening.adapters.outbound.read_model.screening_stats import SqlScreeningStatsReadModel
from sazon.screening.adapters.outbound.system import SystemClock
from sazon.screening.application.ports.inbound import GetScreeningStatsPort
from sazon.screening.application.queries.get_screening_stats import GetScreeningStats


@dataclass(frozen=True, slots=True)
class Container:
    settings: Settings
    engine: AsyncEngine
    # DBOS cron schedules, applied at startup. The re-engagement sweep is added here once
    # SendDueNudges exists: a workflow in screening.adapters.inbound.scheduler, e.g.
    # {"schedule_name": "screening-nudge-sweep", "workflow_fn": nudge_sweep,
    #  "schedule": "*/5 * * * *"}
    schedules: list[ScheduleInput] = field(default_factory=list)
    # The Screening use cases, for the HTTP adapter. None until the remaining outbound
    # adapters (service areas, FAQ, templates, candidate pipeline) exist; the routes answer
    # 503 meanwhile.
    screening: ScreeningUseCases | None = None
    # The recruiter dashboard's use cases and query services, for the HTTP adapter.
    recruitment: RecruitmentUseCases | None = None
    # Screening analytics for the dashboard. Needs no LLM, so it is wired already.
    screening_stats: GetScreeningStatsPort | None = None


def build(settings: Settings) -> Container:
    durable_execution.configure(settings)
    engine = make_engine(settings.database_url)
    sessions = make_sessions(engine)
    return Container(
        settings=settings,
        engine=engine,
        recruitment=recruitment_on(sessions, SystemClock()),
        screening_stats=GetScreeningStats(stats=SqlScreeningStatsReadModel(sessions)),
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
