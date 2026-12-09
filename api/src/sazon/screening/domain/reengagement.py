"""ReengagementPolicy: when to nudge a silent applicant, and when to give up.

Silence is measured from the applicant's last message (or the start, if they never wrote), and
only while the agent is waiting for them. Nudges at 2 h and 24 h, abandoned at 72 h, and no
messages during quiet hours in the applicant's local time. Abandoning sends nothing, so it isn't
held back by quiet hours.
"""

from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo

from sazon.screening.domain.screening import Role, Screening

NUDGE_AFTER: tuple[timedelta, ...] = (timedelta(hours=2), timedelta(hours=24))
ABANDON_AFTER = timedelta(hours=72)
MIN_GAP_BETWEEN_NUDGES = timedelta(hours=2)
QUIET_HOURS_START = time(21)
QUIET_HOURS_END = time(9)


@dataclass(frozen=True, slots=True)
class SendNudge:
    number: int


@dataclass(frozen=True, slots=True)
class Abandon:
    pass


type ReengagementDecision = SendNudge | Abandon | None


def is_quiet_hour(local: time) -> bool:
    return local >= QUIET_HOURS_START or local < QUIET_HOURS_END


def decide(screening: Screening, *, now: datetime, applicant_tz: tzinfo) -> ReengagementDecision:
    last = screening.last_message
    if not screening.is_open or last is None or last.role is Role.APPLICANT:
        return None  # closed, not started, or it's our turn to reply

    silence = now - (screening.last_applicant_message_at or screening.started_at)
    if silence >= ABANDON_AFTER:
        return Abandon()

    sent = len(screening.nudges)
    due = sum(silence >= threshold for threshold in NUDGE_AFTER)
    if due <= sent:
        return None
    if screening.nudges and now - screening.nudges[-1].sent_at < MIN_GAP_BETWEEN_NUDGES:
        return None  # catching up after downtime: don't send two nudges back to back
    if is_quiet_hour(now.astimezone(applicant_tz).time()):
        return None
    return SendNudge(sent + 1)
