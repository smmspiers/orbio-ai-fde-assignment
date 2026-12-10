from datetime import date, timedelta
from uuid import uuid4

import pytest

from sazon.screening.domain.criteria import ClarificationReason, Criterion, Stage
from sazon.screening.domain.errors import (
    ConsentRequired,
    NudgeOutOfOrder,
    RecapNotReady,
    ScreeningClosed,
)
from sazon.screening.domain.outcome import DisqualificationReason, EscalationReason, OutcomeKind
from sazon.screening.domain.screening import (
    ERASED_TEXT,
    Accepted,
    ClarificationNeeded,
    Disqualified,
    Escalated,
    Role,
    Screening,
    Warned,
)
from sazon.screening.domain.values import (
    Answer,
    Confidence,
    Country,
    DeliveryExperience,
    DriversLicence,
    FullName,
)
from sazon.shared_kernel.ids import ScreeningId
from sazon.shared_kernel.language import Language
from support.screening_builders import (
    NOW,
    all_answers,
    fully_answered,
    licence,
    lisbon,
    madrid,
    name,
    new_screening,
    start,
)


def test_answers_need_consent_first() -> None:
    screening = new_screening(consent=False)
    with pytest.raises(ConsentRequired):
        screening.record_answer(name(), now=NOW)


def test_declining_consent_closes_as_opted_out_at_the_consent_stage() -> None:
    screening = new_screening(consent=False)
    outcome = screening.decline_consent(now=NOW)
    assert (outcome.kind, outcome.stage) == (OutcomeKind.OPTED_OUT, Stage.CONSENT)


def test_happy_path_ends_qualified_only_after_the_recap_is_confirmed() -> None:
    screening = new_screening()
    for answer in all_answers():
        assert isinstance(screening.record_answer(answer, now=NOW), Accepted)
        assert screening.is_open

    assert screening.current_stage is Stage.RECAP
    outcome = screening.confirm_recap(now=NOW)
    assert (outcome.kind, outcome.stage) == (OutcomeKind.QUALIFIED, Stage.RECAP)


def test_recap_cannot_be_confirmed_with_criteria_missing() -> None:
    screening = new_screening()
    screening.record_answer(name(), now=NOW)
    with pytest.raises(RecapNotReady):
        screening.confirm_recap(now=NOW)


def test_answers_can_arrive_in_any_order() -> None:
    screening = new_screening()
    screening.record_answer(madrid(), now=NOW)
    assert screening.missing_criteria[0] is Criterion.FULL_NAME
    assert screening.current_stage is Stage.FULL_NAME


def test_no_licence_disqualifies_immediately_at_the_licence_stage() -> None:
    screening = new_screening()
    screening.record_answer(madrid(), now=NOW)
    screening.record_answer(name(), now=NOW)
    result = screening.record_answer(licence(held=False), now=NOW)

    assert result == Disqualified(DisqualificationReason.NO_LICENCE)
    assert screening.outcome is not None
    assert screening.outcome.stage is Stage.DRIVERS_LICENCE
    with pytest.raises(ScreeningClosed):
        screening.record_answer(madrid(), now=NOW)


def test_outside_the_service_area_disqualifies() -> None:
    screening = new_screening()
    result = screening.record_answer(lisbon(), now=NOW)
    assert result == Disqualified(DisqualificationReason.OUTSIDE_SERVICE_AREA)


def test_a_correction_replaces_the_earlier_answer() -> None:
    screening = new_screening()
    screening.record_answer(name("Ana García"), now=NOW)
    result = screening.record_answer(name("Ana Gómez"), now=NOW)

    assert result == Accepted(Criterion.FULL_NAME, Confidence.HIGH, corrected=True)
    assert screening.answers[Criterion.FULL_NAME].value == FullName("Ana Gómez")


def test_correcting_a_knockout_to_a_failing_value_disqualifies() -> None:
    screening = fully_answered()
    result = screening.record_answer(licence(held=False), now=NOW)
    assert result == Disqualified(DisqualificationReason.NO_LICENCE)


def test_an_ambiguous_answer_is_clarified_once_then_kept_as_a_low_confidence_guess() -> None:
    screening = new_screening()
    unsure = Answer(DriversLicence(held=True), "lo tengo casi", confidence=Confidence.LOW)

    first = screening.record_answer(unsure, now=NOW)
    assert first == ClarificationNeeded(Criterion.DRIVERS_LICENCE, ClarificationReason.AMBIGUOUS)
    assert Criterion.DRIVERS_LICENCE not in screening.answers
    assert screening.current_stage is Stage.DRIVERS_LICENCE

    second = screening.record_answer(unsure, now=NOW)
    assert second == Accepted(Criterion.DRIVERS_LICENCE, Confidence.LOW, corrected=False)
    assert screening.pending_clarification is None


def test_a_name_without_a_surname_is_asked_about_once() -> None:
    screening = new_screening()
    first = screening.record_answer(name("Ana"), now=NOW)
    assert first == ClarificationNeeded(Criterion.FULL_NAME, ClarificationReason.MISSING_SURNAME)
    second = screening.record_answer(name("Ana"), now=NOW)
    assert second == Accepted(Criterion.FULL_NAME, Confidence.LOW, corrected=False)


@pytest.mark.parametrize(("years", "checked"), [(30, False), (31, True), (50, True)])
def test_an_unlikely_number_of_years_is_checked_once(years: int, checked: bool) -> None:
    """ "Fifty" may be "fifteen" misheard, or a typo: ask once, then keep it, flagged."""
    screening = new_screening()
    answer = Answer(DeliveryExperience(years, ("Deliveroo",)), raw_quote=f"{years} years")

    first = screening.record_answer(answer, now=NOW)

    if not checked:
        assert first == Accepted(Criterion.EXPERIENCE, Confidence.HIGH, corrected=False)
        return
    assert first == ClarificationNeeded(Criterion.EXPERIENCE, ClarificationReason.UNLIKELY)
    second = screening.record_answer(answer, now=NOW)
    assert second == Accepted(Criterion.EXPERIENCE, Confidence.LOW, corrected=False)


def test_where_they_say_they_are_replaces_the_guessed_country() -> None:
    screening = Screening.start(ScreeningId(uuid4()), now=NOW, country=Country.MEXICO)
    assert screening.country is Country.MEXICO
    screening.give_consent(now=NOW)

    screening.record_answer(madrid(), now=NOW)

    assert screening.country is Country.SPAIN


def test_a_place_outside_our_countries_keeps_the_guess() -> None:
    screening = Screening.start(ScreeningId(uuid4()), now=NOW, country=Country.SPAIN)
    screening.give_consent(now=NOW)
    screening.record_answer(lisbon(), now=NOW)
    assert screening.country is Country.SPAIN


def test_an_invalid_answer_is_clarified_twice_then_escalated() -> None:
    screening = new_screening()
    past = start(on=date(2026, 12, 1))
    for _ in range(2):
        result = screening.record_answer(past, now=NOW)
        assert result == ClarificationNeeded(Criterion.START_DATE, ClarificationReason.DATE_IN_PAST)

    assert screening.record_answer(past, now=NOW) == Escalated(EscalationReason.REPEATED_CONFUSION)
    assert screening.outcome is not None
    assert screening.outcome.stage is Stage.START_DATE


def test_unparseable_answers_count_towards_escalation() -> None:
    screening = new_screening()
    reason = ClarificationReason.UNKNOWN_PLACE
    screening.reject_answer(Criterion.LOCATION, reason, now=NOW)
    screening.reject_answer(Criterion.LOCATION, reason, now=NOW)
    result = screening.reject_answer(Criterion.LOCATION, reason, now=NOW)
    assert isinstance(result, Escalated)


def test_a_valid_answer_clears_the_pending_clarification() -> None:
    screening = new_screening()
    screening.reject_answer(Criterion.LOCATION, ClarificationReason.UNKNOWN_PLACE, now=NOW)
    screening.record_answer(madrid(), now=NOW)
    assert screening.pending_clarification is None


def test_recap_waits_for_an_open_clarification() -> None:
    screening = fully_answered()
    screening.reject_answer(Criterion.FULL_NAME, ClarificationReason.NOT_A_NAME, now=NOW)
    with pytest.raises(RecapNotReady):
        screening.confirm_recap(now=NOW)


def test_abuse_gets_one_warning_then_escalates() -> None:
    screening = new_screening()
    assert screening.report_abuse(now=NOW) == Warned()
    assert screening.report_abuse(now=NOW) == Escalated(EscalationReason.ABUSE)


def test_abuse_that_asks_for_a_person_is_handed_over_at_once() -> None:
    screening = new_screening()
    escalated = screening.report_abuse(now=NOW, asks_for_person=True)
    assert escalated == Escalated(EscalationReason.ABUSE)
    assert not screening.is_open


def test_asking_for_a_human_escalates() -> None:
    screening = new_screening()
    assert screening.request_human(now=NOW) == Escalated(EscalationReason.REQUESTED_HUMAN)
    assert not screening.is_open


def test_a_message_after_abandonment_resumes_the_screening() -> None:
    screening = new_screening()
    screening.record_answer(madrid(), now=NOW)
    screening.record_answer(name(), now=NOW)
    screening.abandon(now=NOW)

    screening.receive("perdona, sigo aquí", now=NOW + timedelta(days=4))
    assert screening.is_open
    assert screening.current_stage is Stage.DRIVERS_LICENCE


def test_a_message_after_other_outcomes_is_kept_but_changes_nothing() -> None:
    screening = new_screening()
    screening.record_answer(licence(held=False), now=NOW)
    screening.receive("vale, gracias", now=NOW)
    assert not screening.is_open
    assert screening.transcript[-1].role is Role.APPLICANT


def test_transcript_records_both_sides_in_the_current_language() -> None:
    screening = new_screening()
    screening.receive("hi, I'm Ana", now=NOW)
    screening.follow_language(asked_for=None, written_in=Language.ENGLISH)
    screening.reply("Nice to meet you, Ana!", now=NOW)

    assert [m.role for m in screening.transcript] == [Role.APPLICANT, Role.AGENT]
    assert screening.transcript[-1].language is Language.ENGLISH


@pytest.mark.parametrize(
    ("asked_for", "written_in", "speaks"),
    [
        (None, Language.ENGLISH, Language.ENGLISH),  # written in English
        (None, None, Language.SPANISH),  # mixed or too short: stays
        (Language.ENGLISH, Language.SPANISH, Language.ENGLISH),  # "¿podemos seguir en inglés?"
    ],
)
def test_the_language_follows_the_applicant_but_not_a_mixed_message(
    asked_for: Language | None, written_in: Language | None, speaks: Language
) -> None:
    screening = new_screening()
    screening.follow_language(asked_for=asked_for, written_in=written_in)
    assert screening.language is speaks


def test_nudges_must_be_recorded_in_order() -> None:
    screening = new_screening()
    screening.record_nudge(1, "¿Sigues ahí?", now=NOW)
    with pytest.raises(NudgeOutOfOrder):
        screening.record_nudge(1, "¿Sigues ahí?", now=NOW)


def test_erasure_keeps_analytics_but_drops_personal_data() -> None:
    screening = fully_answered()
    screening.receive("me llamo Ana García", now=NOW)
    screening.erase_personal_data(now=NOW)

    assert screening.answers == {}
    assert all(m.text == ERASED_TEXT for m in screening.transcript)
    assert screening.outcome is not None
    assert screening.outcome.kind is OutcomeKind.OPTED_OUT
    with pytest.raises(ScreeningClosed):
        screening.receive("hola", now=NOW)
