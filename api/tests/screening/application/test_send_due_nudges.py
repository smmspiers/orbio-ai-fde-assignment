from datetime import timedelta

from sazon.screening.application.dto import NudgeReport
from sazon.screening.domain.outcome import OutcomeKind
from sazon.shared_kernel.ids import ScreeningId
from support.screening_app import ScreeningApp


async def started(app: ScreeningApp) -> ScreeningId:
    return await app.new_screening()  # greeting sent at NOW; the applicant hasn't replied


async def test_nothing_is_due_straight_away() -> None:
    app = ScreeningApp()
    await started(app)
    assert await app.send_due_nudges.execute() == NudgeReport()


async def test_a_silent_applicant_is_nudged_and_the_nudge_delivered() -> None:
    app = ScreeningApp()
    screening_id = await started(app)
    app.clock.advance(timedelta(hours=2))

    assert await app.send_due_nudges.execute() == NudgeReport(nudged=1)
    assert app.messenger.sent == [(screening_id, "nudge 1[es]")]
    assert app.stored(screening_id).transcript[-1].text == "nudge 1[es]"


async def test_running_twice_sends_one_nudge() -> None:
    app = ScreeningApp()
    await started(app)
    app.clock.advance(timedelta(hours=2))
    await app.send_due_nudges.execute()
    assert await app.send_due_nudges.execute() == NudgeReport()
    assert len(app.messenger.sent) == 1


async def test_abandons_after_three_days() -> None:
    app = ScreeningApp()
    screening_id = await started(app)
    app.clock.advance(timedelta(hours=72))

    assert await app.send_due_nudges.execute() == NudgeReport(abandoned=1)
    outcome = app.stored(screening_id).outcome
    assert outcome is not None
    assert outcome.kind is OutcomeKind.ABANDONED
    assert app.messenger.sent == []


async def test_one_failing_screening_does_not_stop_the_others() -> None:
    app = ScreeningApp()
    unreachable, reachable = await started(app), await started(app)
    app.messenger.unreachable.add(unreachable)
    app.clock.advance(timedelta(hours=2))

    assert await app.send_due_nudges.execute() == NudgeReport(nudged=1, failed=1)
    assert app.messenger.sent == [(reachable, "nudge 1[es]")]


async def test_claim_then_send_a_failed_delivery_is_not_retried() -> None:
    app = ScreeningApp()
    screening_id = await started(app)
    app.messenger.unreachable.add(screening_id)
    app.clock.advance(timedelta(hours=2))
    await app.send_due_nudges.execute()

    app.messenger.unreachable.clear()
    app.clock.advance(timedelta(minutes=5))
    assert await app.send_due_nudges.execute() == NudgeReport()  # at most once: no duplicate
    assert len(app.stored(screening_id).nudges) == 1
