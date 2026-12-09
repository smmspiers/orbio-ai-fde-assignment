"""Test helpers for building screenings in a given state."""

from datetime import UTC, date, datetime
from uuid import uuid4

from sazon.screening.domain.screening import Screening
from sazon.screening.domain.values import (
    Answer,
    Availability,
    AvailabilityOption,
    Country,
    DeliveryExperience,
    DriversLicence,
    FullName,
    Location,
    SchedulePreference,
    Shift,
    StartDate,
)
from sazon.shared_kernel.ids import ScreeningId

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


def new_screening(*, consent: bool = True) -> Screening:
    screening = Screening.start(ScreeningId(uuid4()), now=NOW)
    if consent:
        screening.give_consent(now=NOW)
    return screening


def name(value: str = "Ana García") -> Answer:
    return Answer(FullName(value), raw_quote=value)


def licence(*, held: bool = True) -> Answer:
    return Answer(DriversLicence(held=held), raw_quote="sí" if held else "no")


def madrid() -> Answer:
    location = Location("Madrid", served=True, country=Country.SPAIN, zone="Vallecas")
    return Answer(location, raw_quote="Vallecas")


def lisbon() -> Answer:
    return Answer(Location("Lisboa", served=False), raw_quote="Lisboa")


def availability() -> Answer:
    return Answer(Availability(frozenset({AvailabilityOption.FULL_TIME})), raw_quote="completa")


def schedule() -> Answer:
    return Answer(SchedulePreference(frozenset({Shift.EVENING})), raw_quote="por la noche")


def experience() -> Answer:
    return Answer(DeliveryExperience(2, ("glovo",)), raw_quote="2 años en Glovo")


def start(on: date = date(2026, 12, 14)) -> Answer:
    return Answer(StartDate(on), raw_quote="el lunes")


def all_answers() -> list[Answer]:
    return [name(), licence(), madrid(), availability(), schedule(), experience(), start()]


def fully_answered() -> Screening:
    screening = new_screening()
    for answer in all_answers():
        screening.record_answer(answer, now=NOW)
    return screening
