"""Value objects for the screening answers.

Each answer value validates its own shape and knows which criterion it answers, so an answer can
never be filed under the wrong criterion. Natural-language parsing is not done here: the LLM
adapter proposes typed values ("en dos semanas" → a date), and these classes only validate them.
"""

import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from enum import StrEnum
from typing import ClassVar

from sazon.screening.domain.criteria import ClarificationReason, Criterion
from sazon.screening.domain.errors import InvalidAnswer

MAX_NAME_LENGTH = 120
# María-José, O'Brien (straight or curly apostrophe), Ma. Guadalupe
_NAME_PUNCTUATION = frozenset(" -'.\u2019")
MAX_YEARS_EXPERIENCE = 60
PLAUSIBLE_YEARS_EXPERIENCE = 30  # beyond this, check the number once before recording it
HIRING_HORIZON = timedelta(days=180)


class Confidence(StrEnum):
    HIGH = "high"
    LOW = "low"  # flagged to the recruiter


@dataclass(frozen=True, slots=True)
class FullName:
    criterion: ClassVar[Criterion] = Criterion.FULL_NAME
    value: str

    def __post_init__(self) -> None:
        cleaned = " ".join(self.value.split())
        if not cleaned:
            raise InvalidAnswer(ClarificationReason.EMPTY)
        if len(cleaned) > MAX_NAME_LENGTH or not all(
            ch.isalpha() or ch in _NAME_PUNCTUATION for ch in cleaned
        ):
            raise InvalidAnswer(ClarificationReason.NOT_A_NAME)
        object.__setattr__(self, "value", cleaned)

    @property
    def has_surname(self) -> bool:
        return len(self.value.split()) >= 2  # first name + at least one surname


@dataclass(frozen=True, slots=True)
class DriversLicence:
    criterion: ClassVar[Criterion] = Criterion.DRIVERS_LICENCE
    held: bool


class Country(StrEnum):
    SPAIN = "ES"
    MEXICO = "MX"


@dataclass(frozen=True, slots=True)
class Location:
    """A place, already resolved against the service areas by the application layer."""

    criterion: ClassVar[Criterion] = Criterion.LOCATION
    city: str
    served: bool
    country: Country | None = None
    zone: str | None = None

    def __post_init__(self) -> None:
        city = self.city.strip()
        if not city:
            raise InvalidAnswer(ClarificationReason.EMPTY)
        if self.served and self.country is None:
            msg = "a served location must have a country"
            raise ValueError(msg)
        object.__setattr__(self, "city", city)


class AvailabilityOption(StrEnum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    WEEKENDS = "weekends"


@dataclass(frozen=True, slots=True)
class Availability:
    criterion: ClassVar[Criterion] = Criterion.AVAILABILITY
    options: frozenset[AvailabilityOption]

    def __post_init__(self) -> None:
        if not self.options:
            raise InvalidAnswer(ClarificationReason.NO_OPTION_CHOSEN)


class Shift(StrEnum):
    MORNING = "morning"
    AFTERNOON = "afternoon"
    EVENING = "evening"
    FLEXIBLE = "flexible"


@dataclass(frozen=True, slots=True)
class SchedulePreference:
    criterion: ClassVar[Criterion] = Criterion.SCHEDULE
    shifts: frozenset[Shift]

    def __post_init__(self) -> None:
        if not self.shifts:
            raise InvalidAnswer(ClarificationReason.NO_OPTION_CHOSEN)
        if Shift.FLEXIBLE in self.shifts:  # "flexible, mornings preferred" is still flexible
            object.__setattr__(self, "shifts", frozenset({Shift.FLEXIBLE}))


_KNOWN_PLATFORMS = {
    "glovo": "Glovo",
    "ubereats": "Uber Eats",
    "uber": "Uber Eats",
    "rappi": "Rappi",
    "didi": "DiDi Food",
    "didifood": "DiDi Food",
    "justeat": "Just Eat",
    "deliveroo": "Deliveroo",
    "amazonflex": "Amazon Flex",
}


def _canonical_platform(name: str) -> str:
    key = re.sub(r"[^a-z0-9]", "", name.lower())
    return _KNOWN_PLATFORMS.get(key, " ".join(name.split()))


@dataclass(frozen=True, slots=True)
class DeliveryExperience:
    """Years of delivery work and the platforms used. No experience (0 years) is a valid answer.

    ``platforms`` is None until the applicant has said which apps they used, if any: the years
    and the apps are asked as two questions, and ``()`` means none.
    """

    criterion: ClassVar[Criterion] = Criterion.EXPERIENCE
    years: float
    platforms: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if math.isnan(self.years) or not 0 <= self.years <= MAX_YEARS_EXPERIENCE:
            raise InvalidAnswer(ClarificationReason.OUT_OF_RANGE)
        if self.platforms is not None:
            canonical = (_canonical_platform(p) for p in self.platforms if p.strip())
            object.__setattr__(self, "platforms", tuple(dict.fromkeys(canonical)))

    @property
    def platforms_unknown(self) -> bool:
        """Has delivered, but hasn't said on which apps yet."""
        return self.years > 0 and self.platforms is None


@dataclass(frozen=True, slots=True)
class StartDate:
    criterion: ClassVar[Criterion] = Criterion.START_DATE
    value: date

    def problem_on(self, today: date) -> ClarificationReason | None:
        """Whether this date is acceptable as of ``today``; validity depends on when it's asked."""
        if self.value < today:
            return ClarificationReason.DATE_IN_PAST
        if self.value > today + HIRING_HORIZON:
            return ClarificationReason.DATE_TOO_FAR
        return None


type AnswerValue = (
    FullName
    | DriversLicence
    | Location
    | Availability
    | SchedulePreference
    | DeliveryExperience
    | StartDate
)


@dataclass(frozen=True, slots=True)
class Answer:
    """A value for a criterion plus the applicant's exact words, so recruiters see what was said."""

    value: AnswerValue
    raw_quote: str
    confidence: Confidence = Confidence.HIGH

    @property
    def criterion(self) -> Criterion:
        return self.value.criterion
