"""Async database engine and sessions shared by the persistence adapters.

All contexts' SQLModel tables register on the single ``SQLModel.metadata``, which Alembic migrates.

Sessions come from SQLAlchemy's ``async_scoped_session``, scoped to the running asyncio task
(``make_sessions``): one request, one task, one session (APPROACH.md §3.5a).
"""

from asyncio import current_task

from sqlalchemy import NullPool, make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    async_scoped_session,
    async_sessionmaker,
    create_async_engine,
)
from sqlmodel.ext.asyncio.session import AsyncSession

type Sessions = async_scoped_session[AsyncSession]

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
