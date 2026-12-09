"""A real SQLite database, built by the Alembic migrations, for adapter tests."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.ext.asyncio import AsyncEngine

from sazon.platform.db import Sessions, make_engine, make_sessions

API_DIR = Path(__file__).parents[2]


def migrate(directory: Path) -> str:
    """Builds ``sazon.sqlite`` in ``directory`` with the migrations; returns its URL."""
    url = f"sqlite:///{directory / 'sazon.sqlite'}"
    config = Config(API_DIR / "alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["configure_logger"] = False  # leave pytest's log capture in place
    command.upgrade(config, "head")
    return url


def migrated_engine(directory: Path) -> AsyncEngine:
    return make_engine(migrate(directory))


def migrated_sessions(directory: Path) -> Sessions:
    """The session registry over a migrated database, as ``bootstrap`` builds it."""
    return make_sessions(migrated_engine(directory))
