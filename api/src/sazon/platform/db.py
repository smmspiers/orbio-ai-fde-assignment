"""Async database engine, sessions, transactions and column types for the persistence adapters.

All contexts' SQLModel tables register on the single ``SQLModel.metadata``, which Alembic migrates.

Sessions come from SQLAlchemy's ``async_scoped_session``, scoped to the running asyncio task
(``make_sessions``): one request, one task, one session. Every repository call runs in
``transaction(sessions)``: its own transaction, committed when the call returns. Inside a
``SqlUnitOfWork``, the call is in the same task, so it gets the unit of work's session and joins
its transaction instead, whichever context the repository belongs to (architecture.md §3.5a).
"""

from asyncio import current_task
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from types import TracebackType
from typing import Self

from sqlalchemy import DateTime, Dialect, NullPool, TypeDecorator, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    async_scoped_session,
    async_sessionmaker,
    create_async_engine,
)
from sqlmodel.ext.asyncio.session import AsyncSession

type Sessions = async_scoped_session[AsyncSession]

_IN_UNIT_OF_WORK = "sazon.in_unit_of_work"  # a flag in the session's ``info``

_ASYNC_DRIVERS = {"sqlite": "sqlite+aiosqlite", "postgresql": "postgresql+psycopg"}


def async_url(database_url: str) -> str:
    """The same database through an async driver. Settings and Alembic keep the plain URL."""
    url = make_url(database_url)
    return url.set(drivername=_ASYNC_DRIVERS.get(url.drivername, url.drivername)).render_as_string(
        hide_password=False
    )


def make_engine(database_url: str) -> AsyncEngine:
    url = async_url(database_url)
    if url.startswith("sqlite"):
        # A SQLite connection is just a file handle, and a pooled one is tied to the event loop
        # that opened it; without a pool, tests and evals can drive one database from any loop.
        return create_async_engine(url, poolclass=NullPool)
    return create_async_engine(url)


def make_sessions(engine: AsyncEngine) -> Sessions:
    """The session registry the repositories and the unit of work share: one per asyncio task."""
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    return async_scoped_session(factory, scopefunc=current_task)


@asynccontextmanager
async def transaction(sessions: Sessions) -> AsyncGenerator[AsyncSession]:
    """The session for one repository call: the open unit of work's, or a new transaction that
    commits when the block ends and rolls back if it raises."""
    session = sessions()
    if session.info.get(_IN_UNIT_OF_WORK):
        yield session
        return
    try:
        yield session
        await session.commit()
    finally:
        await sessions.remove()  # closing rolls back anything left uncommitted


class SqlUnitOfWork:
    """One transaction that every repository call made inside ``async with uow:`` (in the same
    task) joins. Leaving without ``commit()`` rolls all of it back."""

    def __init__(self, sessions: Sessions) -> None:
        self._sessions = sessions

    async def __aenter__(self) -> Self:
        if self._open():
            msg = "unit of work already in progress"
            raise RuntimeError(msg)
        self._sessions().info[_IN_UNIT_OF_WORK] = True
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._sessions.remove()  # rolls back unless committed

    async def commit(self) -> None:
        if not self._open():
            msg = "use the unit of work inside `async with uow:`"
            raise RuntimeError(msg)
        await self._sessions().commit()

    def _open(self) -> bool:
        return self._sessions.registry.has() and bool(self._sessions().info.get(_IN_UNIT_OF_WORK))


class UtcDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetimes on every backend.

    SQLite has no time zone type and hands back naive datetimes; this stores UTC and re-attaches
    it on the way out, so the domain only ever sees aware datetimes. Naive input is refused.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            msg = "naive datetime: the domain works in aware UTC"
            raise ValueError(msg)
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
