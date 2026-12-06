"""Claims and executes one job at a time per lane worker."""

from __future__ import annotations

import logging

from app.jobs import queue
from app.jobs.handlers import HANDLERS, JobContext, record_queue_wait, target_deleted
from app.jobs.queue import Lane
from app.providers.errors import ProviderError
from app.services.deletion import PurgeBusy

log = logging.getLogger("hanashi.jobs")


async def process_one(ctx: JobContext, *, lane: Lane, owner: str) -> bool:
    """Run at most one due job from ``lane``. Returns True if a job was claimed."""
    async with ctx.sessionmaker() as db:
        job = await queue.claim(db, lane=lane, owner=owner, lease_seconds=ctx.settings.job_lease_seconds)
    if job is None:
        return False
    handler = HANDLERS.get(job.kind)
    extra = {
        "job_id": str(job.id),
        "kind": job.kind,
        "lane": lane,
        "attempt": job.attempts,
        "queue_wait_ms": job.wait_ms,
    }
    if job.lane == "voice" and "turn_id" in job.payload:
        await record_queue_wait(ctx, job)

    if handler is None or job.attempts > job.max_attempts:
        # Unknown kind, or leases kept expiring (worker crashes) past the attempt budget.
        code = "internal_error" if handler is None else "lease_expired"
        async with ctx.sessionmaker() as db:
            outcome = await queue.fail(db, job, error=code, retryable=False, base_seconds=0)
        if outcome == "failed" and handler is not None:
            await handler.on_permanent_failure(ctx, job, code)
        log.error("job abandoned", extra={**extra, "error_code": code})
        return True

    try:
        if await target_deleted(ctx, job):
            log.info("job skipped: session deleted", extra=extra)
        else:
            await handler.run(ctx, job)
    except ProviderError as exc:
        code, retryable, detail = exc.code.value, exc.retryable, str(exc)
    except PurgeBusy as exc:
        code, retryable, detail = "busy", True, str(exc)
    except Exception as exc:
        log.exception("job raised", extra=extra)
        code, retryable, detail = "internal_error", True, type(exc).__name__
    else:
        async with ctx.sessionmaker() as db:
            if not await queue.complete(db, job):
                log.warning("job lease lost before completion", extra=extra)
        log.info("job succeeded", extra=extra)
        return True

    async with ctx.sessionmaker() as db:
        outcome = await queue.fail(
            db, job, error=detail, retryable=retryable, base_seconds=ctx.settings.job_retry_base_seconds
        )
    log.warning("job failed", extra={**extra, "error_code": code, "outcome": outcome})
    if outcome == "failed":
        await handler.on_permanent_failure(ctx, job, code)
    return True
