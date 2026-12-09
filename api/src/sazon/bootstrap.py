"""Composition root: the only module that knows every concrete adapter.

It builds the outbound adapters and injects them into the use cases. The HTTP app (``main``),
the CLI chat and the eval runner all call ``build`` so they run exactly the same wiring.
Use cases and adapters are added here as they are implemented.
"""

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from sazon.platform.db import make_engine
from sazon.platform.settings import Settings


@dataclass(frozen=True, slots=True)
class Container:
    settings: Settings
    engine: AsyncEngine


def build(settings: Settings) -> Container:
    return Container(settings=settings, engine=make_engine(settings.database_url))
