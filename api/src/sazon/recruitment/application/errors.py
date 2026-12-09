"""Application errors: failures outside the domain's rules (missing data, races)."""

from sazon.shared_kernel.ids import CandidateId


class ApplicationError(Exception):
    """Base class for Recruitment application errors."""


class CandidateNotFound(ApplicationError):
    def __init__(self, candidate_id: CandidateId) -> None:
        super().__init__(f"no candidate {candidate_id}")
        self.candidate_id = candidate_id


class ConcurrentUpdate(ApplicationError):
    """The candidate changed since it was loaded (optimistic locking). Reload and retry."""

    def __init__(self, candidate_id: CandidateId) -> None:
        super().__init__(f"candidate {candidate_id} was changed concurrently")
        self.candidate_id = candidate_id
