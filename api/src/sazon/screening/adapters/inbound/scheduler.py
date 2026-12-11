"""Scheduler inbound adapter: a DBOS cron workflow that runs ``SendDueNudges``.

See architecture.md §3.9. Every few minutes DBOS starts ``nudge_sweep`` with a workflow ID derived
from the scheduled time, so each tick runs once even with several processes sharing the database.
The sweep runs as a single DBOS **step**: once it has finished, recovering the workflow after a
crash won't run it again. A crash *during* the sweep re-runs it, which is safe because
``SendDueNudges`` is idempotent (numbered, version-checked nudges; claim, then send).

DBOS stores a schedule's ``context`` in its database, so the use case can't travel through it.
``bootstrap`` hands it over with ``schedules(...)``, which also returns the schedule to apply at
launch. The workflow and its step are ``async``: DBOS runs them on the API's event loop, where the
use case awaits the database and the messenger like any request.
"""

import logging
from dataclasses import asdict
from datetime import datetime
from typing import Any

from dbos import DBOS, ScheduleInput

from sazon.screening.application.ports.inbound import SendDueNudgesPort

log = logging.getLogger(__name__)

SCHEDULE_NAME = "screening-nudge-sweep"

_send_due_nudges: SendDueNudgesPort | None = None


def schedules(send_due_nudges: SendDueNudgesPort, *, cron: str) -> list[ScheduleInput]:
    """Binds the use case the workflow runs, and returns its schedule for ``DBOS.launch``."""
    global _send_due_nudges
    _send_due_nudges = send_due_nudges
    return [{"schedule_name": SCHEDULE_NAME, "workflow_fn": nudge_sweep, "schedule": cron}]


@DBOS.workflow(name="screening.nudge_sweep")
async def nudge_sweep(scheduled_time: datetime, context: Any) -> None:  # noqa: ANN401 - DBOS's signature
    report = await _sweep()
    log.info("nudge sweep for %s: %s", scheduled_time.isoformat(), report)


@DBOS.step(name="screening.send_due_nudges")
async def _sweep() -> dict[str, int]:
    if _send_due_nudges is None:
        msg = "nudge sweep scheduled before bootstrap bound SendDueNudges"
        raise RuntimeError(msg)
    return asdict(await _send_due_nudges.execute())  # plain data, so DBOS can checkpoint it
