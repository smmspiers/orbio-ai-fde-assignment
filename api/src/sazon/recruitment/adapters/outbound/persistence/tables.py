"""SQLModel tables for the Recruitment context. Table models only: never the domain, never the API.

``candidate.status`` is the current pipeline status, denormalised from the history so the
recruiter's list can filter on it with an index.
"""

from datetime import date, datetime
from uuid import UUID

from sqlalchemy import JSON
from sqlmodel import Field, SQLModel

from sazon.platform.db import UtcDateTime


class CandidateRow(SQLModel, table=True):
    __tablename__ = "candidate"

    id: UUID = Field(primary_key=True)  # = screening.id; no foreign key across contexts
    version: int
    status: str = Field(index=True)
    qualified_at: datetime = Field(sa_type=UtcDateTime, index=True)
    full_name: str
    language: str
    city: str = Field(index=True)
    country: str | None = None
    zone: str | None = None
    availability: list[str] = Field(sa_type=JSON)
    shifts: list[str] = Field(sa_type=JSON)
    years_experience: float
    platforms: list[str] = Field(sa_type=JSON)
    start_date: date
    raw_quotes: dict[str, str] = Field(default_factory=dict, sa_type=JSON)
    low_confidence: list[str] = Field(default_factory=list, sa_type=JSON)
    summary: str | None = None
    interview_at: datetime | None = Field(default=None, sa_type=UtcDateTime)
    erased_at: datetime | None = Field(default=None, sa_type=UtcDateTime)


class StatusChangeRow(SQLModel, table=True):
    __tablename__ = "candidate_status_change"

    candidate_id: UUID = Field(primary_key=True, foreign_key="candidate.id", ondelete="CASCADE")
    position: int = Field(primary_key=True)
    status: str
    changed_at: datetime = Field(sa_type=UtcDateTime)
    by: str | None = None
    reason: str | None = None


class NoteRow(SQLModel, table=True):
    __tablename__ = "candidate_note"

    candidate_id: UUID = Field(primary_key=True, foreign_key="candidate.id", ondelete="CASCADE")
    position: int = Field(primary_key=True)
    author: str
    text: str
    written_at: datetime = Field(sa_type=UtcDateTime)
