"""EligibilityPolicy: the knockout rules. The only place that decides who is disqualified."""

from sazon.screening.domain.outcome import DisqualificationReason
from sazon.screening.domain.values import AnswerValue, DriversLicence, Location


def knockout_reason(value: AnswerValue) -> DisqualificationReason | None:
    match value:
        case DriversLicence(held=False):
            return DisqualificationReason.NO_LICENCE
        case Location(served=False):
            return DisqualificationReason.OUTSIDE_SERVICE_AREA
        case _:
            return None
