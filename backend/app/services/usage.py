"""Provider usage telemetry (FR-116). Records identifiers and counts, never content or keys."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import ProviderUsageEvent
from app.providers.types import ProviderUsage


async def record_usage(
    maker: async_sessionmaker[AsyncSession],
    *,
    stage: str,
    provider: str,
    model_id: str,
    latency_ms: int,
    session_id: uuid.UUID | None,
    turn_id: uuid.UUID | None,
    usage: ProviderUsage | None = None,
    error_code: str | None = None,
    request_id: str | None = None,
) -> None:
    async with maker() as db:
        db.add(
            ProviderUsageEvent(
                session_id=session_id,
                turn_id=turn_id,
                stage=stage,
                provider=provider,
                model_id=model_id,
                latency_ms=latency_ms,
                usage_json=usage.model_dump(exclude_none=True) if usage else None,
                # Local models have no per-call price; hosted rate tables come with M9 (NFR-11).
                cost_estimate_usd=None,
                status="error" if error_code else "ok",
                error_code=error_code,
                request_id=request_id,
            )
        )
        await db.commit()
