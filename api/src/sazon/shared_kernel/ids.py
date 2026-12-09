"""Identifiers shared by both contexts: a Candidate keeps its Screening's id for traceability."""

from typing import NewType
from uuid import UUID

ScreeningId = NewType("ScreeningId", UUID)
CandidateId = NewType("CandidateId", UUID)
