"""The recruiter's decisions: shortlist, schedule an interview, hire, reject, add a note.

Each is one use case over one Candidate in one transaction; they share the load-change-save
step, so they live together rather than in five near-identical modules.
"""

from collections.abc import Callable
from datetime import datetime

from sazon.recruitment.application.dto import (
    AddNoteRequest,
    HireRequest,
    RejectRequest,
    ScheduleInterviewRequest,
    ShortlistRequest,
)
from sazon.recruitment.application.ports.outbound import CandidateRepository, Clock
from sazon.recruitment.domain.candidate import Candidate
from sazon.shared_kernel.ids import CandidateId


class _Decision:
    def __init__(self, *, candidates: CandidateRepository, clock: Clock) -> None:
        self._candidates = candidates
        self._clock = clock

    async def _change(
        self, candidate_id: CandidateId, change: Callable[[Candidate, datetime], object]
    ) -> None:
        candidate = await self._candidates.get(candidate_id)
        change(candidate, self._clock.now())
        await self._candidates.save(candidate)


class ShortlistCandidate(_Decision):
    async def execute(self, request: ShortlistRequest) -> None:
        await self._change(
            request.candidate_id, lambda c, now: c.shortlist(by=request.recruiter, now=now)
        )


class ScheduleInterview(_Decision):
    async def execute(self, request: ScheduleInterviewRequest) -> None:
        await self._change(
            request.candidate_id,
            lambda c, now: c.schedule_interview(request.at, by=request.recruiter, now=now),
        )


class HireCandidate(_Decision):
    async def execute(self, request: HireRequest) -> None:
        await self._change(
            request.candidate_id, lambda c, now: c.hire(by=request.recruiter, now=now)
        )


class RejectCandidate(_Decision):
    async def execute(self, request: RejectRequest) -> None:
        await self._change(
            request.candidate_id,
            lambda c, now: c.reject(request.reason, by=request.recruiter, now=now),
        )


class AddRecruiterNote(_Decision):
    async def execute(self, request: AddNoteRequest) -> None:
        await self._change(
            request.candidate_id,
            lambda c, now: c.add_note(request.text, author=request.author, now=now),
        )
