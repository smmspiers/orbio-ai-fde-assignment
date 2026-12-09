"""Application errors: failures outside the domain's rules (missing data, races, outages)."""

from sazon.shared_kernel.ids import ScreeningId


class ApplicationError(Exception):
    """Base class for Screening application errors."""


class ScreeningNotFound(ApplicationError):
    def __init__(self, screening_id: ScreeningId) -> None:
        super().__init__(f"no screening {screening_id}")
        self.screening_id = screening_id


class ConcurrentUpdate(ApplicationError):
    """The screening changed since it was loaded (optimistic locking). Retry on fresh state."""

    def __init__(self, screening_id: ScreeningId) -> None:
        super().__init__(f"screening {screening_id} was changed concurrently")
        self.screening_id = screening_id


class AgentUnavailable(ApplicationError):
    """The LLM could not produce a turn (outage, timeout, retries exhausted)."""
