"""SQLModel tables for the Screening context. Table models only: never the domain, never the API.

One row per screening, with the outcome in plain columns so analytics can ``GROUP BY`` it, and
child tables for answers, the transcript and nudges. ``awaiting_reply_since`` is denormalised for
the nudge sweep: set only while the screening is open and the agent spoke last.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import JSON, Index
from sqlmodel import Field, SQLModel

from sazon.platform.db import UtcDateTime


class ScreeningRow(SQLModel, table=True):
    __tablename__ = "screening"
    __table_args__ = (Index("ix_screening_awaiting_reply_since", "awaiting_reply_since"),)

    id: UUID = Field(primary_key=True)
    version: int
    started_at: datetime = Field(sa_type=UtcDateTime)
    language: str
    country: str | None = None  # "ES" / "MX": guessed at the start, then where they said
    stage: str  # current stage, for the dashboard and drop-off analytics
    consent_given_at: datetime | None = Field(default=None, sa_type=UtcDateTime)
    clarifications: dict[str, int] = Field(default_factory=dict, sa_type=JSON)
    pending_clarification_criterion: str | None = None
    pending_clarification_reason: str | None = None
    abuse_warnings: int = 0
    outcome_kind: str | None = Field(default=None, index=True)
    outcome_stage: str | None = None
    outcome_decided_at: datetime | None = Field(default=None, sa_type=UtcDateTime)
    disqualification_reason: str | None = None
    escalation_reason: str | None = None
    awaiting_reply_since: datetime | None = Field(default=None, sa_type=UtcDateTime)
    erased_at: datetime | None = Field(default=None, sa_type=UtcDateTime)


class AnswerRow(SQLModel, table=True):
    __tablename__ = "screening_answer"

    screening_id: UUID = Field(primary_key=True, foreign_key="screening.id", ondelete="CASCADE")
    criterion: str = Field(primary_key=True)
    value: dict[str, Any] = Field(sa_type=JSON)
    raw_quote: str
    confidence: str


class MessageRow(SQLModel, table=True):
    __tablename__ = "screening_message"

    screening_id: UUID = Field(primary_key=True, foreign_key="screening.id", ondelete="CASCADE")
    position: int = Field(primary_key=True)
    role: str
    text: str
    sent_at: datetime = Field(sa_type=UtcDateTime)
    language: str


class NudgeRow(SQLModel, table=True):
    """The primary key ``(screening_id, number)`` makes a duplicate nudge impossible."""

    __tablename__ = "screening_nudge"

    screening_id: UUID = Field(primary_key=True, foreign_key="screening.id", ondelete="CASCADE")
    number: int = Field(primary_key=True)
    sent_at: datetime = Field(sa_type=UtcDateTime)
