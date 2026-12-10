"""SendDueNudges: re-engage silent applicants, or mark them abandoned.

Triggered every few minutes by the scheduler (a DBOS workflow). Safe to run twice:
- one transaction per screening, so one failure doesn't roll back the others
- nudges are numbered and the save is version-checked, so a concurrent or repeated run can't
  record the same nudge twice
- claim, then send: the nudge is committed before it's delivered, so a crash between the two
  loses at most one reminder rather than sending a duplicate
"""

import logging
from typing import Literal

from sazon.screening.application.dto import NudgeReport
from sazon.screening.application.errors import ConcurrentUpdate
from sazon.screening.application.ports.outbound import (
    ApplicantMessenger,
    Clock,
    MessageTemplates,
    ScreeningRepository,
    ServiceAreaDirectory,
)
from sazon.screening.domain.criteria import Criterion
from sazon.screening.domain.reengagement import NUDGE_AFTER, Abandon, decide
from sazon.screening.domain.values import Location
from sazon.shared_kernel.ids import ScreeningId

logger = logging.getLogger(__name__)


class SendDueNudges:
    def __init__(
        self,
        *,
        screenings: ScreeningRepository,
        clock: Clock,
        directory: ServiceAreaDirectory,
        templates: MessageTemplates,
        messenger: ApplicantMessenger,
    ) -> None:
        self._screenings = screenings
        self._clock = clock
        self._directory = directory
        self._templates = templates
        self._messenger = messenger

    async def execute(self) -> NudgeReport:
        now = self._clock.now()
        candidates = await self._screenings.awaiting_reply(silent_since=now - NUDGE_AFTER[0])

        nudged = abandoned = skipped = failed = 0
        for screening_id in candidates:
            try:
                outcome = await self._handle(screening_id)
            except ConcurrentUpdate:
                skipped += 1  # the applicant replied, or another run got there first
                continue
            except Exception:
                logger.exception("re-engagement failed for screening %s", screening_id)
                failed += 1
                continue
            nudged += outcome == "nudged"
            abandoned += outcome == "abandoned"
        return NudgeReport(nudged=nudged, abandoned=abandoned, skipped=skipped, failed=failed)

    async def _handle(self, screening_id: ScreeningId) -> Literal["nudged", "abandoned"] | None:
        now = self._clock.now()
        screening = await self._screenings.get(screening_id)
        location = screening.answers.get(Criterion.LOCATION)
        tz = self._directory.timezone_of(
            location.value if location and isinstance(location.value, Location) else None,
            screening.country,
        )
        decision = decide(screening, now=now, applicant_tz=tz)
        if decision is None:
            return None
        if isinstance(decision, Abandon):
            screening.abandon(now=now)
            await self._screenings.save(screening)
            return "abandoned"
        text = self._templates.nudge(decision.number, screening.language)
        screening.record_nudge(decision.number, text, now=now)
        await self._screenings.save(screening)
        await self._messenger.send(screening_id, text)  # after the save: claim, then send
        return "nudged"
