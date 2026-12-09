"""The Candidate aggregate root: a screened applicant in the recruiter's pipeline.

Invariants:
- only the moves in ``status.ALLOWED`` (new → shortlisted → interview → hired, rejected from any
  open status); hired and rejected are final
- a rejection needs a reason; a note needs text
- after erasure nothing can change, and nothing personal is kept

The profile is a snapshot of what the screening collected. Recruitment never edits it: it is the
applicant's own answers, and a recruiter's view of them goes in notes.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime

from sazon.recruitment.domain.errors import (
    CandidateErased,
    EmptyNote,
    InvalidTransition,
    ReasonRequired,
)
from sazon.recruitment.domain.status import PipelineStatus, can_move
from sazon.shared_kernel.ids import CandidateId
from sazon.shared_kernel.language import Language

ERASED = "[erased]"
MAX_TEXT = 2000


@dataclass(frozen=True, slots=True, kw_only=True)
class CandidateProfile:
    full_name: str
    language: Language
    city: str
    country: str | None
    zone: str | None
    availability: tuple[str, ...]
    shifts: tuple[str, ...]
    years_experience: float
    platforms: tuple[str, ...]
    start_date: date
    raw_quotes: Mapping[str, str] = field(default_factory=dict)  # criterion → applicant's words
    low_confidence: tuple[str, ...] = ()  # criteria the recruiter should double-check
    summary: str | None = None

    def erased(self) -> CandidateProfile:
        """Keeps what analytics needs (where, when, how experienced); drops what identifies."""
        return replace(
            self, full_name=ERASED, zone=None, raw_quotes={}, low_confidence=(), summary=None
        )


@dataclass(frozen=True, slots=True)
class Note:
    author: str
    text: str
    written_at: datetime


@dataclass(frozen=True, slots=True)
class StatusChange:
    status: PipelineStatus
    changed_at: datetime
    by: str | None  # None: the system (the screening created the candidate)
    reason: str | None = None


@dataclass(eq=False, kw_only=True)
class Candidate:
    id: CandidateId  # the same UUID as the screening it came from
    profile: CandidateProfile
    history: list[StatusChange]
    notes: list[Note] = field(default_factory=list)
    interview_at: datetime | None = None
    erased_at: datetime | None = None
    version: int = 0  # optimistic locking, maintained by the repository

    @classmethod
    def from_screening(
        cls, candidate_id: CandidateId, profile: CandidateProfile, *, qualified_at: datetime
    ) -> Candidate:
        return cls(
            id=candidate_id,
            profile=profile,
            history=[StatusChange(PipelineStatus.NEW, qualified_at, by=None)],
        )

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Candidate) and other.id == self.id

    def __hash__(self) -> int:
        return hash(self.id)

    # ── state ──────────────────────────────────────────────────────────────────────────────

    @property
    def status(self) -> PipelineStatus:
        return self.history[-1].status

    @property
    def rejection_reason(self) -> str | None:
        last = self.history[-1]
        return last.reason if last.status is PipelineStatus.REJECTED else None

    # ── decisions ──────────────────────────────────────────────────────────────────────────

    def shortlist(self, *, by: str, now: datetime) -> None:
        self._move(PipelineStatus.SHORTLISTED, by=by, now=now)

    def schedule_interview(self, at: datetime, *, by: str, now: datetime) -> None:
        """Moves a shortlisted candidate to interview, or reschedules an interview."""
        if self.status is not PipelineStatus.INTERVIEW:
            self._move(PipelineStatus.INTERVIEW, by=by, now=now)
        self.interview_at = at

    def hire(self, *, by: str, now: datetime) -> None:
        self._move(PipelineStatus.HIRED, by=by, now=now)

    def reject(self, reason: str, *, by: str, now: datetime) -> None:
        reason = " ".join(reason.split())
        if not reason:
            raise ReasonRequired
        self._move(PipelineStatus.REJECTED, by=by, now=now, reason=reason[:MAX_TEXT])

    def add_note(self, text: str, *, author: str, now: datetime) -> Note:
        self._require_not_erased()
        text = text.strip()
        if not text:
            raise EmptyNote
        note = Note(author, text[:MAX_TEXT], now)
        self.notes.append(note)
        return note

    # ── privacy ────────────────────────────────────────────────────────────────────────────

    def erase_personal_data(self, *, now: datetime) -> None:
        """GDPR / LFPDPPP erasure. Status history stays (no personal data, needed for counts);
        rejection reasons and notes go, since recruiters may have written about the person."""
        self.profile = self.profile.erased()
        self.notes.clear()
        self.history = [replace(change, reason=None) for change in self.history]
        self.erased_at = self.erased_at or now

    # ── internals ──────────────────────────────────────────────────────────────────────────

    def _move(
        self, target: PipelineStatus, *, by: str, now: datetime, reason: str | None = None
    ) -> None:
        self._require_not_erased()
        if not can_move(self.status, target):
            raise InvalidTransition(self.status, target)
        self.history.append(StatusChange(target, now, by=by, reason=reason))

    def _require_not_erased(self) -> None:
        if self.erased_at is not None:
            raise CandidateErased
