"""Liveness/readiness probes used by Docker health checks (M0 exit test)."""

from __future__ import annotations

import asyncio
import tempfile
from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy import text

from app.db.session import alembic_heads, current_db_revisions

router = APIRouter(prefix="/health", tags=["health"])

CHECK_TIMEOUT_SECONDS = 2.0


class LiveResponse(BaseModel):
    status: Literal["ok"]


class ReadinessCheck(BaseModel):
    name: str
    status: Literal["ok", "failed"]
    detail: str | None = None


class BreakerState(BaseModel):
    """A model or speech service's circuit breaker in this process (ADR 040), named by the roles
    that use it, not by its address."""

    roles: list[str]
    state: Literal["closed", "open", "half_open"]
    failures: int


class ReadyResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: list[ReadinessCheck]
    # Reported, not checked: a model being down does not make the API unready (ADR 040).
    breakers: list[BreakerState] = []


@router.get("/live", response_model=LiveResponse, operation_id="getLiveness")
async def live() -> LiveResponse:
    """Process is up. Performs no dependency checks."""
    return LiveResponse(status="ok")


@router.get(
    "/ready",
    response_model=ReadyResponse,
    operation_id="getReadiness",
    responses={503: {"model": ReadyResponse, "description": "A dependency is not ready"}},
)
async def ready(request: Request, response: Response) -> ReadyResponse:
    """Database reachable, schema at Alembic head, audio storage writable, dictionary loaded."""
    state = request.app.state
    engine = state.engine
    settings = state.settings

    async def database() -> str | None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return None

    async def migrations() -> str | None:
        current = await current_db_revisions(engine)
        heads = alembic_heads()
        if current != heads:
            raise RuntimeError(f"schema at {sorted(current) or 'none'}, expected {sorted(heads)}")
        return None

    async def audio_storage() -> str | None:
        def probe() -> None:
            path = settings.audio_storage_dir
            if not path.is_dir():
                raise RuntimeError("audio storage directory missing")
            with tempfile.NamedTemporaryFile(dir=path, prefix=".ready-"):
                pass

        await asyncio.to_thread(probe)
        return None

    async def dictionary() -> str | None:
        prov = state.providers.dictionary.get_version()
        return f"{prov.name} {prov.dataset_version}" + (" (fixture)" if prov.is_fixture else "")

    probes: dict[str, Callable[[], Awaitable[str | None]]] = {
        "database": database,
        "migrations": migrations,
        "audio_storage": audio_storage,
        "dictionary": dictionary,
    }
    checks: list[ReadinessCheck] = []
    for name, fn in probes.items():
        try:
            detail = await asyncio.wait_for(fn(), CHECK_TIMEOUT_SECONDS)
            checks.append(ReadinessCheck(name=name, status="ok", detail=detail))
        except Exception as exc:  # noqa: BLE001 - readiness must report, not raise
            # Only the exception type (and our own messages) is exposed; never connection strings.
            msg = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
            checks.append(ReadinessCheck(name=name, status="failed", detail=msg))
    ok = all(c.status == "ok" for c in checks)
    if not ok:
        response.status_code = 503
    breakers = state.providers.breakers.all() if state.providers.breakers else []
    return ReadyResponse(
        status="ready" if ok else "not_ready",
        checks=checks,
        breakers=[BreakerState(roles=sorted(b.roles), state=b.state, failures=b.failures) for b in breakers],
    )
