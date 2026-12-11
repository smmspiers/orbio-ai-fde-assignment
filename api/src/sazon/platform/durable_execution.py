"""DBOS durable execution: workflow checkpoints and cron schedules stored in a database.

DBOS replaces an in-process scheduler (architecture.md §3.9). It runs on SQLite for the build and
on Postgres in production. The code is the same; only ``SAZON_DBOS_SYSTEM_DATABASE_URL`` changes.

Scheduled runs are at-least-once, each keyed by a deterministic workflow ID derived from its
scheduled time, so the same tick never runs twice even across processes. The use cases they
trigger must still be idempotent, because a step can re-run after a crash.

Workflows are declared only in inbound adapters (e.g. ``<context>.adapters.inbound.scheduler``),
never in use cases or the domain; import-linter forbids ``dbos`` there.
"""

from dbos import DBOS, DBOSConfig, ScheduleInput

from sazon.platform.settings import Settings


def configure(settings: Settings) -> None:
    DBOS(
        config=DBOSConfig(
            name="sazon",
            system_database_url=settings.dbos_system_database_url,
            log_level=settings.dbos_log_level,
        )
    )


def launch(schedules: list[ScheduleInput]) -> None:
    """Start DBOS (recovering interrupted workflows), then create or replace the schedules.

    ``apply_schedules`` is atomic and idempotent, so running it on every startup is safe.
    """
    DBOS.launch()
    if schedules:
        DBOS.apply_schedules(schedules)


def shutdown() -> None:
    DBOS.destroy()
