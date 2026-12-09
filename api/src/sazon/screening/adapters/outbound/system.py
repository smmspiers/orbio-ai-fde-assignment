"""``Clock`` and ``IdGenerator`` from the system."""

from datetime import UTC, datetime
from uuid import uuid7

from sazon.shared_kernel.ids import ScreeningId


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)


class Uuid7Ids:
    """Time-ordered UUIDs: new rows land at the end of the primary-key index."""

    def new_screening_id(self) -> ScreeningId:
        return ScreeningId(uuid7())
