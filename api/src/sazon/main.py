"""FastAPI application factory.

Run with: ``uvicorn sazon.main:create_app --factory --reload``.
Each bounded context contributes its own router from ``<context>.adapters.inbound.http``;
they are mounted under ``/api`` here.
"""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from sazon.bootstrap import build
from sazon.platform import durable_execution
from sazon.platform.settings import Settings, get_settings
from sazon.recruitment.adapters.inbound import http as recruitment_http
from sazon.screening.adapters.inbound import http as screening_http


class Health(BaseModel):
    status: str


def create_app(settings: Settings | None = None) -> FastAPI:
    container = build(settings or get_settings())

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None]:
        durable_execution.launch(container.schedules)
        try:
            yield
        finally:
            # DBOS waits ~1 s for its threads to stop: off the loop, so requests still
            # finishing during a graceful shutdown aren't stalled.
            await asyncio.to_thread(durable_execution.shutdown)
            await container.engine.dispose()

    app = FastAPI(title="Grupo Sazón Screening API", version="0.1.0", lifespan=lifespan)
    app.state.screening = container.screening
    app.state.recruitment = container.recruitment
    app.state.screening_stats = container.screening_stats
    app.add_middleware(
        CORSMiddleware,
        allow_origins=container.settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api = APIRouter(prefix="/api")

    @api.get("/health", tags=["platform"], operation_id="health")
    async def health() -> Health:
        return Health(status="ok")

    api.include_router(screening_http.router)
    api.include_router(screening_http.analytics_router)
    api.include_router(screening_http.voice_router)
    api.include_router(recruitment_http.router)
    app.include_router(api)
    return app
