"""Domain errors: an operation the pipeline's rules don't allow."""

from sazon.recruitment.domain.status import PipelineStatus


class DomainError(Exception):
    """Base class for rule violations in the Recruitment context."""


class InvalidTransition(DomainError):
    def __init__(self, current: PipelineStatus, target: PipelineStatus) -> None:
        super().__init__(f"a {current} candidate can't become {target}")
        self.current = current
        self.target = target


class ReasonRequired(DomainError):
    def __init__(self) -> None:
        super().__init__("a rejection needs a reason")


class EmptyNote(DomainError):
    def __init__(self) -> None:
        super().__init__("a note needs some text")


class CandidateErased(DomainError):
    def __init__(self) -> None:
        super().__init__("the candidate's personal data has been erased")
