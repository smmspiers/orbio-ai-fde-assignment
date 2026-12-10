import pytest

from sazon.screening.domain.criteria import ClarificationReason, Criterion, Stage
from sazon.screening.domain.errors import RecapNotReady
from sazon.screening.domain.flow import (
    Ask,
    AskConsent,
    AskPlatforms,
    Clarify,
    Close,
    ConfirmRecap,
    next_action,
)
from sazon.screening.domain.values import Answer, DeliveryExperience
from support.screening_builders import (
    NOW,
    all_answers,
    availability,
    fully_answered,
    licence,
    madrid,
    name,
    new_screening,
    schedule,
)


def test_consent_comes_first() -> None:
    assert next_action(new_screening(consent=False)) == AskConsent()


def test_asks_the_first_missing_criterion_in_order() -> None:
    screening = new_screening()
    assert next_action(screening) == Ask(Criterion.LOCATION)
    screening.record_answer(madrid(), now=NOW)
    assert next_action(screening) == Ask(Criterion.FULL_NAME)
    screening.record_answer(name(), now=NOW)
    assert next_action(screening) == Ask(Criterion.DRIVERS_LICENCE)


def test_a_pending_clarification_takes_priority() -> None:
    screening = new_screening()
    screening.reject_answer(Criterion.LOCATION, ClarificationReason.UNKNOWN_PLACE, now=NOW)
    assert next_action(screening) == Clarify(Criterion.LOCATION, ClarificationReason.UNKNOWN_PLACE)


def test_recap_once_everything_is_answered() -> None:
    assert next_action(fully_answered()) == ConfirmRecap()


def test_closed_screenings_only_close() -> None:
    screening = new_screening()
    screening.record_answer(licence(held=False), now=NOW)
    action = next_action(screening)
    assert isinstance(action, Close)
    assert action.outcome == screening.outcome


def years(value: float) -> Answer:
    return Answer(DeliveryExperience(value), raw_quote=f"{value:g} años")


def up_to_experience(experience: Answer):
    screening = new_screening()
    for answer in (name(), licence(), madrid(), availability(), schedule(), experience):
        screening.record_answer(answer, now=NOW)
    return screening


def test_the_apps_are_asked_after_the_years_as_their_own_question() -> None:
    screening = up_to_experience(years(2))
    assert next_action(screening) == AskPlatforms()
    assert screening.current_stage is Stage.EXPERIENCE

    screening.record_platforms(("glovo",), "con Glovo", now=NOW)

    assert next_action(screening) == Ask(Criterion.START_DATE)
    stored = screening.answers[Criterion.EXPERIENCE]
    assert stored.value == DeliveryExperience(2, ("Glovo",))
    assert stored.raw_quote == "2 años / con Glovo"


def test_no_experience_means_no_question_about_apps() -> None:
    assert next_action(up_to_experience(years(0))) == Ask(Criterion.START_DATE)


def test_apps_given_with_the_years_are_not_asked_again() -> None:
    with_apps = Answer(DeliveryExperience(2, ("Glovo",)), raw_quote="2 años en Glovo")
    assert next_action(up_to_experience(with_apps)) == Ask(Criterion.START_DATE)


def test_earlier_questions_come_before_the_apps() -> None:
    screening = new_screening()
    screening.record_answer(years(2), now=NOW)
    assert next_action(screening) == Ask(Criterion.LOCATION)


def test_the_recap_waits_for_the_apps() -> None:
    screening = new_screening()
    for answer in all_answers():
        screening.record_answer(answer, now=NOW)
    screening.record_answer(years(3), now=NOW)  # corrected, without the apps
    assert next_action(screening) == AskPlatforms()
    with pytest.raises(RecapNotReady):
        screening.confirm_recap(now=NOW)
