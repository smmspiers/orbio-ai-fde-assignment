"""Explicit mapping between the Candidate aggregate and its rows."""

from sazon.recruitment.adapters.outbound.persistence.tables import (
    CandidateRow,
    NoteRow,
    StatusChangeRow,
)
from sazon.recruitment.domain.candidate import Candidate, CandidateProfile, Note, StatusChange
from sazon.recruitment.domain.status import PipelineStatus
from sazon.shared_kernel.ids import CandidateId
from sazon.shared_kernel.language import Language


def candidate_row(candidate: Candidate, *, version: int) -> CandidateRow:
    profile = candidate.profile
    return CandidateRow(
        id=candidate.id,
        version=version,
        status=candidate.status,
        qualified_at=candidate.history[0].changed_at,
        full_name=profile.full_name,
        language=profile.language,
        city=profile.city,
        country=profile.country,
        zone=profile.zone,
        availability=list(profile.availability),
        shifts=list(profile.shifts),
        years_experience=profile.years_experience,
        platforms=list(profile.platforms),
        start_date=profile.start_date,
        raw_quotes=dict(profile.raw_quotes),
        low_confidence=list(profile.low_confidence),
        summary=profile.summary,
        interview_at=candidate.interview_at,
        erased_at=candidate.erased_at,
    )


def child_rows(candidate: Candidate) -> list[StatusChangeRow | NoteRow]:
    history: list[StatusChangeRow | NoteRow] = [
        StatusChangeRow(
            candidate_id=candidate.id,
            position=i,
            status=change.status,
            changed_at=change.changed_at,
            by=change.by,
            reason=change.reason,
        )
        for i, change in enumerate(candidate.history)
    ]
    notes = [
        NoteRow(
            candidate_id=candidate.id,
            position=i,
            author=note.author,
            text=note.text,
            written_at=note.written_at,
        )
        for i, note in enumerate(candidate.notes)
    ]
    return history + notes


def to_candidate(
    row: CandidateRow, history: list[StatusChangeRow], notes: list[NoteRow]
) -> Candidate:
    return Candidate(
        id=CandidateId(row.id),
        profile=CandidateProfile(
            full_name=row.full_name,
            language=Language(row.language),
            city=row.city,
            country=row.country,
            zone=row.zone,
            availability=tuple(row.availability),
            shifts=tuple(row.shifts),
            years_experience=row.years_experience,
            platforms=tuple(row.platforms),
            start_date=row.start_date,
            raw_quotes=dict(row.raw_quotes),
            low_confidence=tuple(row.low_confidence),
            summary=row.summary,
        ),
        history=[
            StatusChange(PipelineStatus(h.status), h.changed_at, by=h.by, reason=h.reason)
            for h in sorted(history, key=lambda h: h.position)
        ],
        notes=[
            Note(n.author, n.text, n.written_at) for n in sorted(notes, key=lambda n: n.position)
        ],
        interview_at=row.interview_at,
        erased_at=row.erased_at,
        version=row.version,
    )
