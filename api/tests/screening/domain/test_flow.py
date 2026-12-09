from sazon.screening.domain.criteria import ClarificationReason, Criterion
from sazon.screening.domain.flow import Ask, AskConsent, Clarify, Close, ConfirmRecap, next_action
from support.screening_builders import NOW, fully_answered, licence, name, new_screening


def test_consent_comes_first() -> None:
    assert next_action(new_screening(consent=False)) == AskConsent()


def test_asks_the_first_missing_criterion_in_order() -> None:
    screening = new_screening()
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
