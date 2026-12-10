"""Domain errors: an operation the screening's rules don't allow."""

from sazon.screening.domain.criteria import ClarificationReason


class DomainError(Exception):
    """Base class for rule violations in the Screening context."""


class ConsentRequired(DomainError):
    def __init__(self) -> None:
        super().__init__("answers can't be recorded before the applicant consents")


class ScreeningClosed(DomainError):
    def __init__(self) -> None:
        super().__init__("the screening already has an outcome")


class ExperienceNotAnswered(DomainError):
    def __init__(self) -> None:
        super().__init__("the apps follow the experience answer, which hasn't been given")


class RecapNotReady(DomainError):
    def __init__(self) -> None:
        super().__init__("the recap can only be confirmed once every criterion is answered")


class NudgeOutOfOrder(DomainError):
    def __init__(self, expected: int, got: int) -> None:
        super().__init__(f"expected nudge {expected}, got {got}")


class InvalidAnswer(DomainError):
    """A proposed value that can't be a valid answer. Carries the reason to clarify."""

    def __init__(self, reason: ClarificationReason) -> None:
        super().__init__(f"invalid answer: {reason}")
        self.reason = reason
