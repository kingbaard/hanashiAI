"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import health, v1
from app.api.errors import install_error_handlers
from app.api.limits import BodySizeLimitMiddleware
from app.audio.store import FilesystemAudioStore
from app.core.logging import configure_logging
from app.core.settings import Settings, get_settings
from app.db.session import create_engine, create_sessionmaker
from app.providers.registry import build_providers

API_VERSION = "0.0.1"
log = logging.getLogger("hanashi.api")


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    # Fail fast on provider misconfiguration (typed configuration_error).
    providers = build_providers(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log.info(
            "api starting",
            extra={
                "app_env": settings.app_env,
                "conversation_model": f"{settings.conversation_provider}/{settings.conversation_model}",
                "analysis_model": f"{settings.analysis_provider}/{settings.analysis_model}",
            },
        )
        log.warning("authentication is disabled (single demo user, ADR 002); do not expose publicly")
        yield
        await app.state.engine.dispose()

    expose_docs = not settings.is_production
    app = FastAPI(
        title="hanashiAI API",
        version=API_VERSION,
        lifespan=lifespan,
        openapi_url="/api/v1/openapi.json" if expose_docs else None,
        docs_url="/api/v1/docs" if expose_docs else None,
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.engine = create_engine(settings.database_url)
    app.state.sessionmaker = create_sessionmaker(app.state.engine)
    app.state.providers = providers
    app.state.voice_samples = {}
    app.state.audio_store = FilesystemAudioStore(settings.audio_storage_dir)

    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_audio_bytes)
    if settings.cors_origin:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=[settings.cors_origin],
            allow_credentials=True,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Content-Type", "Idempotency-Key", "X-CSRF-Token"],
        )

    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(v1.router)
    return app
