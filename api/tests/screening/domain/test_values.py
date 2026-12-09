from datetime import date

import pytest

from sazon.screening.domain.criteria import ClarificationReason, Criterion
from sazon.screening.domain.errors import InvalidAnswer
from sazon.screening.domain.values import (
    Answer,
    Availability,
    DeliveryExperience,
    DriversLicence,
    FullName,
    Location,
    SchedulePreference,
    Shift,
    StartDate,
)

TODAY = date(2026, 12, 9)


def test_full_name_collapses_whitespace_and_detects_a_surname() -> None:
    assert FullName("  Ana   García ").value == "Ana García"
    assert FullName("Ana García").has_surname
    assert FullName("María-José O'Brien").value == "María-José O'Brien"
    assert not FullName("Ana").has_surname


@pytest.mark.parametrize(
    ("raw", "reason"),
    [
        ("   ", ClarificationReason.EMPTY),
        ("R2D2", ClarificationReason.NOT_A_NAME),
        ("Sofia Rossi','unsure':false}},", ClarificationReason.NOT_A_NAME),
    ],
)
def test_full_name_rejects_what_cannot_be_a_name(raw: str, reason: ClarificationReason) -> None:
    with pytest.raises(InvalidAnswer) as error:
        FullName(raw)
    assert error.value.reason is reason


def test_answer_knows_its_criterion_from_the_value() -> None:
    assert Answer(DriversLicence(held=True), raw_quote="sí").criterion is Criterion.DRIVERS_LICENCE


def test_a_served_location_needs_a_country() -> None:
    with pytest.raises(ValueError, match="country"):
        Location("Madrid", served=True)


def test_availability_and_schedule_need_at_least_one_option() -> None:
    with pytest.raises(InvalidAnswer):
        Availability(frozenset())
    with pytest.raises(InvalidAnswer):
        SchedulePreference(frozenset())


def test_flexible_schedule_absorbs_specific_shifts() -> None:
    preference = SchedulePreference(frozenset({Shift.FLEXIBLE, Shift.MORNING}))
    assert preference.shifts == frozenset({Shift.FLEXIBLE})


def test_experience_normalises_and_deduplicates_platforms() -> None:
    experience = DeliveryExperience(3, ("uber eats", "UberEats", "Glovo", "  ", "Mi Barrio"))
    assert experience.platforms == ("Uber Eats", "Glovo", "Mi Barrio")


def test_no_experience_is_a_valid_answer() -> None:
    assert DeliveryExperience(0).years == 0


@pytest.mark.parametrize("years", [-1, 61, float("nan")])
def test_experience_years_must_be_plausible(years: float) -> None:
    with pytest.raises(InvalidAnswer) as error:
        DeliveryExperience(years)
    assert error.value.reason is ClarificationReason.OUT_OF_RANGE


@pytest.mark.parametrize(
    ("on", "problem"),
    [
        (date(2026, 12, 8), ClarificationReason.DATE_IN_PAST),
        (date(2026, 12, 9), None),
        (date(2027, 6, 7), None),
        (date(2027, 6, 8), ClarificationReason.DATE_TOO_FAR),
    ],
)
def test_start_date_must_be_within_the_hiring_horizon(
    on: date, problem: ClarificationReason | None
) -> None:
    assert StartDate(on).problem_on(TODAY) is problem
