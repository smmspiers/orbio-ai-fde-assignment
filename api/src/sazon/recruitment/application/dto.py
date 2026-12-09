"""Requests into the Recruitment application. Plain data: no domain types leak out to callers."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime

from sazon.shared_kernel.ids import CandidateId
from sazon.shared_kernel.language import Language


@dataclass(frozen=True, slots=True, kw_only=True)
class CreateCandidateRequest:
    """A qualified applicant, as Screening hands them over (through its CandidatePipeline)."""

    candidate_id: CandidateId  # the screening's id, kept for traceability
    qualified_at: datetime
    language: Language
    full_name: str
    city: str
    country: str | None
    zone: str | None
    availability: tuple[str, ...]
    shifts: tuple[str, ...]
    years_experience: float
    platforms: tuple[str, ...]
    start_date: date
    raw_quotes: Mapping[str, str] = field(default_factory=dict)
    low_confidence: tuple[str, ...] = ()
    summary: str | None = None


@dataclass(frozen=True, slots=True)
class ShortlistRequest:
    candidate_id: CandidateId
    recruiter: str


@dataclass(frozen=True, slots=True)
class ScheduleInterviewRequest:
    candidate_id: CandidateId
    recruiter: str
    at: datetime


@dataclass(frozen=True, slots=True)
class HireRequest:
    candidate_id: CandidateId
    recruiter: str


@dataclass(frozen=True, slots=True)
class RejectRequest:
    candidate_id: CandidateId
    recruiter: str
    reason: str


@dataclass(frozen=True, slots=True)
class AddNoteRequest:
    candidate_id: CandidateId
    author: str
    text: str
