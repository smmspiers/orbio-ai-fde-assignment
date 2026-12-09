from datetime import UTC, timedelta
from zoneinfo import ZoneInfo

import pytest

from sazon.screening.domain.reengagement import Abandon, SendNudge, decide
from sazon.screening.domain.screening import Screening
from support.screening_builders import NOW, new_screening

MADRID = ZoneInfo("Europe/Madrid")  # NOW (12:00 UTC) is 13:00 in Madrid
MEXICO_CITY = ZoneInfo("America/Mexico_City")  # and 06:00 in Mexico City: quiet hours


def waiting_screening() -> Screening:
    """The applicant wrote at NOW and the agent replied: we're waiting for them."""
    screening = new_screening()
    screening.receive("hola", now=NOW)
    screening.reply("¡Hola! ¿Cómo te llamas?", now=NOW)
    return screening


@pytest.mark.parametrize(
    ("silence", "expected"),
    [
        (timedelta(hours=1), None),
        (timedelta(hours=2), SendNudge(1)),
        (timedelta(hours=72), Abandon()),
    ],
)
def test_nudges_then_abandons_with_silence(silence: timedelta, expected: object) -> None:
    decision = decide(waiting_screening(), now=NOW + silence, applicant_tz=UTC)
    assert decision == expected


def test_second_nudge_after_a_day() -> None:
    screening = waiting_screening()
    screening.record_nudge(1, "¿Sigues ahí?", now=NOW + timedelta(hours=2))
    assert decide(screening, now=NOW + timedelta(hours=23), applicant_tz=UTC) is None
    assert decide(screening, now=NOW + timedelta(hours=24), applicant_tz=UTC) == SendNudge(2)


def test_no_more_than_two_nudges() -> None:
    screening = waiting_screening()
    screening.record_nudge(1, "¿Sigues ahí?", now=NOW + timedelta(hours=2))
    screening.record_nudge(2, "¿Seguimos?", now=NOW + timedelta(hours=24))
    assert decide(screening, now=NOW + timedelta(hours=48), applicant_tz=UTC) is None


def test_catching_up_after_downtime_does_not_send_two_nudges_back_to_back() -> None:
    screening = waiting_screening()
    late = NOW + timedelta(hours=30)
    screening.record_nudge(1, "¿Sigues ahí?", now=late)
    assert decide(screening, now=late + timedelta(minutes=5), applicant_tz=UTC) is None


def test_quiet_hours_hold_nudges_in_the_applicants_time_zone() -> None:
    at = NOW + timedelta(hours=2)  # 15:00 Madrid, 08:00 Mexico City
    assert decide(waiting_screening(), now=at, applicant_tz=MADRID) == SendNudge(1)
    assert decide(waiting_screening(), now=at, applicant_tz=MEXICO_CITY) is None


def test_quiet_hours_do_not_hold_back_abandonment() -> None:
    at = NOW + timedelta(hours=72)
    assert decide(waiting_screening(), now=at, applicant_tz=MEXICO_CITY) == Abandon()


def test_no_nudge_when_it_is_our_turn_to_reply() -> None:
    screening = new_screening()
    screening.receive("hola", now=NOW)
    assert decide(screening, now=NOW + timedelta(hours=5), applicant_tz=UTC) is None


def test_no_nudge_for_closed_screenings() -> None:
    screening = waiting_screening()
    screening.opt_out(now=NOW)
    assert decide(screening, now=NOW + timedelta(hours=5), applicant_tz=UTC) is None
