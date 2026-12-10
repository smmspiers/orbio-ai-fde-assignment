"""The screening criteria, the order they are asked in, and which ones are knockouts."""

from enum import StrEnum


class Criterion(StrEnum):
    """A required piece of information. Declaration order is the asking order."""

    FULL_NAME = "full_name"
    DRIVERS_LICENCE = "drivers_licence"
    LOCATION = "location"
    AVAILABILITY = "availability"
    SCHEDULE = "schedule"
    EXPERIENCE = "experience"
    START_DATE = "start_date"


# Knockouts come straight after the name, so nobody answers five questions only to be turned away.
ASKING_ORDER: tuple[Criterion, ...] = tuple(Criterion)
KNOCKOUTS: frozenset[Criterion] = frozenset({Criterion.DRIVERS_LICENCE, Criterion.LOCATION})


class Stage(StrEnum):
    """Where a screening is. Recorded with the outcome, which gives drop-off analytics."""

    CONSENT = "consent"
    FULL_NAME = "full_name"
    DRIVERS_LICENCE = "drivers_licence"
    LOCATION = "location"
    AVAILABILITY = "availability"
    SCHEDULE = "schedule"
    EXPERIENCE = "experience"
    START_DATE = "start_date"
    RECAP = "recap"

    @classmethod
    def of(cls, criterion: Criterion) -> Stage:
        return cls(criterion.value)


class ClarificationReason(StrEnum):
    """Why an answer could not be accepted as given. The agent words the follow-up."""

    AMBIGUOUS = "ambiguous"
    EMPTY = "empty"
    NOT_A_NAME = "not_a_name"
    MISSING_SURNAME = "missing_surname"
    UNKNOWN_PLACE = "unknown_place"
    NO_OPTION_CHOSEN = "no_option_chosen"
    OUT_OF_RANGE = "out_of_range"
    UNLIKELY = "unlikely"  # possible but surprising ("fifty" for fifteen): check it once
    DATE_IN_PAST = "date_in_past"
    DATE_TOO_FAR = "date_too_far"
