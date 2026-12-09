"""The recruitment pipeline: where a candidate is, and where they can go next."""

from collections.abc import Mapping
from enum import StrEnum


class PipelineStatus(StrEnum):
    NEW = "new"  # just qualified by the screening; waiting for a recruiter
    SHORTLISTED = "shortlisted"
    INTERVIEW = "interview"
    HIRED = "hired"
    REJECTED = "rejected"


ALLOWED: Mapping[PipelineStatus, frozenset[PipelineStatus]] = {
    PipelineStatus.NEW: frozenset({PipelineStatus.SHORTLISTED, PipelineStatus.REJECTED}),
    PipelineStatus.SHORTLISTED: frozenset({PipelineStatus.INTERVIEW, PipelineStatus.REJECTED}),
    PipelineStatus.INTERVIEW: frozenset({PipelineStatus.HIRED, PipelineStatus.REJECTED}),
    PipelineStatus.HIRED: frozenset(),
    PipelineStatus.REJECTED: frozenset(),
}


def can_move(current: PipelineStatus, target: PipelineStatus) -> bool:
    return target in ALLOWED[current]
