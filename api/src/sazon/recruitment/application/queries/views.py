"""Read models: what the query services return, and the filters and paging they take.

Plain data, built straight from the tables by the ``read_model`` adapters: no aggregates on
the read side (architecture.md §3.6).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

from sazon.recruitment.domain.status import PipelineStatus
from sazon.shared_kernel.ids import CandidateId
from sazon.shared_kernel.language import Language

MAX_PAGE_SIZE = 100


class CandidateSort(StrEnum):
    NEWEST = "newest"  # most recently qualified first: the default queue
    START_DATE = "start_date"  # who can start soonest
    EXPERIENCE = "experience"  # most delivery experience first


@dataclass(frozen=True, slots=True, kw_only=True)
class CandidateFilter:
    statuses: frozenset[PipelineStatus] = frozenset()  # empty: any status
    city: str | None = None
    qualified_from: date | None = None
    qualified_to: date | None = None  # inclusive
    search: str | None = None  # part of the name
    needs_review: bool = False  # only candidates with low-confidence answers


@dataclass(frozen=True, slots=True, kw_only=True)
class PageRequest:
    limit: int = 25
    offset: int = 0
    sort: CandidateSort = CandidateSort.NEWEST

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= MAX_PAGE_SIZE or self.offset < 0:
            msg = f"limit must be 1-{MAX_PAGE_SIZE} and offset at least 0"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True, kw_only=True)
class CandidateSummaryView:
    """One row of the recruiter's list."""

    candidate_id: CandidateId
    full_name: str
    status: PipelineStatus
    qualified_at: datetime
    city: str
    zone: str | None
    availability: tuple[str, ...]
    shifts: tuple[str, ...]
    years_experience: float
    platforms: tuple[str, ...]
    start_date: date
    needs_review: tuple[str, ...]  # criteria answered with low confidence
    interview_at: datetime | None


@dataclass(frozen=True, slots=True, kw_only=True)
class CandidatePage:
    items: Sequence[CandidateSummaryView]
    total: int  # matching the filter, across all pages
    limit: int
    offset: int


@dataclass(frozen=True, slots=True)
class StatusChangeView:
    status: PipelineStatus
    changed_at: datetime
    by: str | None
    reason: str | None


@dataclass(frozen=True, slots=True)
class NoteView:
    author: str
    text: str
    written_at: datetime


@dataclass(frozen=True, slots=True)
class TranscriptMessageView:
    from_applicant: bool
    text: str
    sent_at: datetime
    language: Language


@dataclass(frozen=True, slots=True, kw_only=True)
class CandidateDetailView:
    candidate: CandidateSummaryView
    language: Language
    country: str | None
    summary: str | None
    raw_quotes: Mapping[str, str]  # criterion → the applicant's own words
    history: Sequence[StatusChangeView]
    notes: Sequence[NoteView]
    transcript: Sequence[TranscriptMessageView] = field(default_factory=tuple)
    erased: bool = False


@dataclass(frozen=True, slots=True)
class PipelineOverviewView:
    """The dashboard's frame: how many candidates are at each status, and the city filter."""

    status_counts: Mapping[PipelineStatus, int]
    cities: Sequence[str]
