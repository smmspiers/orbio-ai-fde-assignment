"""Composition root: the only module that knows every concrete adapter.

It builds the outbound adapters and injects them into the use cases. The HTTP app (``main``),
the CLI chat and the eval runner all call ``build`` so they run exactly the same wiring.
Use cases and adapters are added here as they are implemented.
"""

from dataclasses import dataclass, field

from dbos import ScheduleInput
from sqlalchemy.ext.asyncio import AsyncEngine

from sazon.platform import durable_execution
from sazon.platform.db import Sessions, make_engine
from sazon.platform.settings import Settings
from sazon.recruitment.adapters.outbound.persistence.repository import SqlCandidateRepository
from sazon.recruitment.application.ports.outbound import Clock
from sazon.recruitment.application.use_cases.create_candidate import CreateCandidate
from sazon.recruitment.application.use_cases.erase_candidate import EraseCandidate
from sazon.screening.adapters.inbound.http import ScreeningUseCases
from sazon.screening.adapters.outbound.candidate_pipeline import RecruitmentPipeline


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


def build(settings: Settings) -> Container:
    durable_execution.configure(settings)
    return Container(settings=settings, engine=make_engine(settings.database_url))


def candidate_pipeline_on(sessions: Sessions, clock: Clock) -> RecruitmentPipeline:
    """Screening's ``CandidatePipeline``: Recruitment's own use cases and repository. Called
    inside Screening's unit of work, the repository joins its transaction, so qualifying an
    applicant and creating their candidate (or erasing both) is all or nothing."""
    candidates = SqlCandidateRepository(sessions)
    return RecruitmentPipeline(
        create=CreateCandidate(candidates=candidates),
        erase=EraseCandidate(candidates=candidates, clock=clock),
    )
