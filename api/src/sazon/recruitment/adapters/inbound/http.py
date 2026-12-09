"""HTTP inbound adapter for the recruiter dashboard: the queue, a candidate, and decisions.

Same shape as Screening's adapter: the routes depend on inbound ports only, the composition root
puts the wired ports on ``app.state.recruitment`` (a ``RecruitmentUseCases``), and the router is
static so it always appears in the OpenAPI schema the web client is generated from.

Reads are ``GET``s over the query services. Decisions are ``POST``s that answer ``204``: the
dashboard refetches the candidate, so a command never has to return a view.

**Who the recruiter is.** There are no logins yet, so the recruiter's name comes in the
``X-Recruiter`` header and is recorded on every decision and note. It's read in one dependency,
``current_recruiter``: real authentication replaces that function, not the routes.
"""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from sazon.recruitment.application.dto import (
    AddNoteRequest,
    HireRequest,
    RejectRequest,
    ScheduleInterviewRequest,
    ShortlistRequest,
)
from sazon.recruitment.application.errors import CandidateNotFound, ConcurrentUpdate
from sazon.recruitment.application.ports.inbound import (
    AddRecruiterNotePort,
    GetCandidateDetailPort,
    GetPipelineOverviewPort,
    HireCandidatePort,
    ListCandidatesPort,
    RejectCandidatePort,
    ScheduleInterviewPort,
    ShortlistCandidatePort,
)
from sazon.recruitment.application.queries.views import (
    MAX_PAGE_SIZE,
    CandidateDetailView,
    CandidateFilter,
    CandidatePage,
    CandidateSort,
    CandidateSummaryView,
    PageRequest,
    PipelineOverviewView,
)
from sazon.recruitment.domain.candidate import MAX_TEXT
from sazon.recruitment.domain.errors import (
    CandidateErased,
    EmptyNote,
    InvalidTransition,
    ReasonRequired,
)
from sazon.recruitment.domain.status import PipelineStatus
from sazon.shared_kernel.ids import CandidateId
from sazon.shared_kernel.language import Language

MAX_RECRUITER_CHARS = 100


@dataclass(frozen=True, slots=True, kw_only=True)
class RecruitmentUseCases:
    """What this adapter needs from the application, as ports."""

    list_candidates: ListCandidatesPort
    get_candidate: GetCandidateDetailPort
    get_overview: GetPipelineOverviewPort
    shortlist: ShortlistCandidatePort
    schedule_interview: ScheduleInterviewPort
    hire: HireCandidatePort
    reject: RejectCandidatePort
    add_note: AddRecruiterNotePort


# ── schemas: the public API contract (camelCase on the wire) ─────────────────────────────────


class _Schema(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


class CandidateListParams(_Schema):
    status: list[PipelineStatus] = Field(default=[], description="Any of these; empty: all.")
    city: str | None = Field(default=None, max_length=100)
    qualified_from: date | None = None
    qualified_to: date | None = Field(default=None, description="Inclusive.")
    search: str | None = Field(default=None, max_length=100, description="Part of the name.")
    needs_review: bool = Field(default=False, description="Only low-confidence answers.")
    sort: CandidateSort = CandidateSort.NEWEST
    limit: int = Field(default=25, ge=1, le=MAX_PAGE_SIZE)
    offset: int = Field(default=0, ge=0)

    def to_filter(self) -> CandidateFilter:
        return CandidateFilter(
            statuses=frozenset(self.status),
            city=self.city,
            qualified_from=self.qualified_from,
            qualified_to=self.qualified_to,
            search=self.search,
            needs_review=self.needs_review,
        )

    def to_page(self) -> PageRequest:
        return PageRequest(limit=self.limit, offset=self.offset, sort=self.sort)


class CandidateSummary(_Schema):
    candidate_id: UUID
    full_name: str
    status: PipelineStatus
    qualified_at: datetime
    city: str
    zone: str | None
    availability: list[str]
    shifts: list[str]
    years_experience: float
    platforms: list[str]
    start_date: date
    needs_review: list[str] = Field(description="Criteria the agent was unsure about.")
    interview_at: datetime | None

    @classmethod
    def of(cls, view: CandidateSummaryView) -> CandidateSummary:
        return cls(
            candidate_id=view.candidate_id,
            full_name=view.full_name,
            status=view.status,
            qualified_at=view.qualified_at,
            city=view.city,
            zone=view.zone,
            availability=list(view.availability),
            shifts=list(view.shifts),
            years_experience=view.years_experience,
            platforms=list(view.platforms),
            start_date=view.start_date,
            needs_review=list(view.needs_review),
            interview_at=view.interview_at,
        )


class CandidateList(_Schema):
    items: list[CandidateSummary]
    total: int = Field(description="Candidates matching the filter, across all pages.")
    limit: int
    offset: int

    @classmethod
    def of(cls, page: CandidatePage) -> CandidateList:
        return cls(
            items=[CandidateSummary.of(item) for item in page.items],
            total=page.total,
            limit=page.limit,
            offset=page.offset,
        )


class StatusChange(_Schema):
    status: PipelineStatus
    changed_at: datetime
    by: str | None = Field(description="None for the screening agent.")
    reason: str | None


class Note(_Schema):
    author: str
    text: str
    written_at: datetime


class TranscriptMessage(_Schema):
    from_applicant: bool
    text: str
    sent_at: datetime
    language: Language


class CandidateDetail(_Schema):
    candidate: CandidateSummary
    language: Language
    country: str | None
    summary: str | None
    raw_quotes: dict[str, str] = Field(description="Criterion → the applicant's own words.")
    history: list[StatusChange]
    notes: list[Note]
    transcript: list[TranscriptMessage]
    erased: bool

    @classmethod
    def of(cls, view: CandidateDetailView) -> CandidateDetail:
        return cls(
            candidate=CandidateSummary.of(view.candidate),
            language=view.language,
            country=view.country,
            summary=view.summary,
            raw_quotes=dict(view.raw_quotes),
            history=[
                StatusChange(status=h.status, changed_at=h.changed_at, by=h.by, reason=h.reason)
                for h in view.history
            ],
            notes=[Note(author=n.author, text=n.text, written_at=n.written_at) for n in view.notes],
            transcript=[
                TranscriptMessage(
                    from_applicant=m.from_applicant,
                    text=m.text,
                    sent_at=m.sent_at,
                    language=m.language,
                )
                for m in view.transcript
            ],
            erased=view.erased,
        )


class PipelineOverview(_Schema):
    status_counts: dict[PipelineStatus, int]
    cities: list[str]

    @classmethod
    def of(cls, view: PipelineOverviewView) -> PipelineOverview:
        return cls(status_counts=dict(view.status_counts), cities=list(view.cities))


class ScheduleInterviewBody(_Schema):
    at: AwareDatetime


class RejectBody(_Schema):
    reason: str = Field(min_length=1, max_length=MAX_TEXT)


class NoteBody(_Schema):
    text: str = Field(min_length=1, max_length=MAX_TEXT)


# ── dependencies ─────────────────────────────────────────────────────────────────────────────


def use_cases(request: Request) -> RecruitmentUseCases:
    wired: RecruitmentUseCases | None = getattr(request.app.state, "recruitment", None)
    if wired is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "recruitment is not configured")
    return wired


def current_recruiter(
    x_recruiter: Annotated[
        str,
        Header(
            min_length=1,
            max_length=MAX_RECRUITER_CHARS,
            description="Who is acting. A placeholder until recruiters sign in.",
        ),
    ],
) -> str:
    name = " ".join(x_recruiter.split())
    if not name:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "X-Recruiter is blank")
    return name


UseCases = Annotated[RecruitmentUseCases, Depends(use_cases)]
Recruiter = Annotated[str, Depends(current_recruiter)]


# ── routes ───────────────────────────────────────────────────────────────────────────────────

router = APIRouter(prefix="/recruiter", tags=["recruitment"])

Responses = dict[int | str, dict[str, Any]]

NOT_FOUND: Responses = {status.HTTP_404_NOT_FOUND: {"description": "No such candidate."}}
CONFLICT: Responses = {
    status.HTTP_409_CONFLICT: {
        "description": "The pipeline doesn't allow this from the candidate's current status, the "
        "candidate was erased, or someone else changed them first: reload and decide again."
    }
}
DECISION: Responses = {**NOT_FOUND, **CONFLICT}


@router.get("/candidates", operation_id="listCandidates")
async def list_candidates(
    params: Annotated[CandidateListParams, Query()], recruitment: UseCases
) -> CandidateList:
    """The queue of qualified candidates, newest first by default."""
    return CandidateList.of(
        await recruitment.list_candidates.execute(params.to_filter(), params.to_page())
    )


@router.get("/candidates/{candidate_id}", operation_id="getCandidate", responses=NOT_FOUND)
async def get_candidate(candidate_id: UUID, recruitment: UseCases) -> CandidateDetail:
    """A candidate's answers, history, notes and screening transcript."""
    with _decision_errors():
        return CandidateDetail.of(
            await recruitment.get_candidate.execute(CandidateId(candidate_id))
        )


@router.get("/overview", operation_id="getPipelineOverview")
async def get_overview(recruitment: UseCases) -> PipelineOverview:
    """Counts per status for the dashboard's tabs, and cities for its filter."""
    return PipelineOverview.of(await recruitment.get_overview.execute())


@router.post(
    "/candidates/{candidate_id}/shortlist",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="shortlistCandidate",
    responses=DECISION,
)
async def shortlist(candidate_id: UUID, recruitment: UseCases, recruiter: Recruiter) -> None:
    with _decision_errors():
        await recruitment.shortlist.execute(ShortlistRequest(CandidateId(candidate_id), recruiter))


@router.post(
    "/candidates/{candidate_id}/interview",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="scheduleInterview",
    responses=DECISION,
)
async def schedule_interview(
    candidate_id: UUID, body: ScheduleInterviewBody, recruitment: UseCases, recruiter: Recruiter
) -> None:
    """Moves a shortlisted candidate to interview, or reschedules their interview."""
    request = ScheduleInterviewRequest(CandidateId(candidate_id), recruiter, body.at)
    with _decision_errors():
        await recruitment.schedule_interview.execute(request)


@router.post(
    "/candidates/{candidate_id}/hire",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="hireCandidate",
    responses=DECISION,
)
async def hire(candidate_id: UUID, recruitment: UseCases, recruiter: Recruiter) -> None:
    with _decision_errors():
        await recruitment.hire.execute(HireRequest(CandidateId(candidate_id), recruiter))


@router.post(
    "/candidates/{candidate_id}/reject",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="rejectCandidate",
    responses=DECISION,
)
async def reject(
    candidate_id: UUID, body: RejectBody, recruitment: UseCases, recruiter: Recruiter
) -> None:
    """Rejects a candidate from any open status. The reason is kept in their history."""
    request = RejectRequest(CandidateId(candidate_id), recruiter, body.reason)
    with _decision_errors():
        await recruitment.reject.execute(request)


@router.post(
    "/candidates/{candidate_id}/notes",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="addRecruiterNote",
    responses=DECISION,
)
async def add_note(
    candidate_id: UUID, body: NoteBody, recruitment: UseCases, recruiter: Recruiter
) -> None:
    with _decision_errors():
        await recruitment.add_note.execute(
            AddNoteRequest(CandidateId(candidate_id), recruiter, body.text)
        )


# ── errors ───────────────────────────────────────────────────────────────────────────────────

_STATUS_OF: Mapping[type[Exception], int] = {
    CandidateNotFound: status.HTTP_404_NOT_FOUND,
    InvalidTransition: status.HTTP_409_CONFLICT,
    CandidateErased: status.HTTP_409_CONFLICT,
    ConcurrentUpdate: status.HTTP_409_CONFLICT,
    ReasonRequired: status.HTTP_422_UNPROCESSABLE_CONTENT,  # e.g. a reason of only spaces
    EmptyNote: status.HTTP_422_UNPROCESSABLE_CONTENT,
}


@contextmanager
def _decision_errors() -> Generator[None]:
    """Turns the application's and domain's errors into HTTP answers, with their message."""
    try:
        yield
    except tuple(_STATUS_OF) as error:
        code = next(c for t, c in _STATUS_OF.items() if isinstance(error, t))
        raise HTTPException(code, str(error)) from error
