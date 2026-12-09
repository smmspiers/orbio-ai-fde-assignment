"""Rows → views, shared by the read models."""

from sazon.recruitment.adapters.outbound.persistence.tables import CandidateRow
from sazon.recruitment.application.queries.views import CandidateSummaryView
from sazon.recruitment.domain.status import PipelineStatus
from sazon.shared_kernel.ids import CandidateId


def summary(row: CandidateRow) -> CandidateSummaryView:
    return CandidateSummaryView(
        candidate_id=CandidateId(row.id),
        full_name=row.full_name,
        status=PipelineStatus(row.status),
        qualified_at=row.qualified_at,
        city=row.city,
        zone=row.zone,
        availability=tuple(row.availability),
        shifts=tuple(row.shifts),
        years_experience=row.years_experience,
        platforms=tuple(row.platforms),
        start_date=row.start_date,
        needs_review=tuple(row.low_confidence),
        interview_at=row.interview_at,
    )
