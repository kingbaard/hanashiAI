"""Claims and executes one job at a time per lane worker."""

from __future__ import annotations

import asyncio
import contextlib
import logging

from app.jobs import queue
from app.jobs.handlers import HANDLERS, Handler, JobContext, record_queue_wait, target_deleted
from app.jobs.hold import reply_hold
from app.jobs.queue import ClaimedJob, Hold, Lane
from app.providers.errors import ProviderError
from app.services.deletion import PurgeBusy

log = logging.getLogger("hanashi.jobs")

GIVE_WAY_POLL_SECONDS = 0.1


async def _run_giving_way(ctx: JobContext, handler: Handler, job: ClaimedJob, hold: Hold) -> bool:
    """Run the handler, but stop it when a reply needs the model. Returns False if stopped.

    Cancelling closes the request, which makes the model server abandon it. Once the job has
    been due for ``hold.max_seconds`` it runs to the end.
    """
    if job.kind not in hold.kinds:
        await handler.run(ctx, job)
        return True
    loop = asyncio.get_running_loop()
    deadline = loop.time() + hold.max_seconds - job.wait_ms / 1000
    task = asyncio.ensure_future(handler.run(ctx, job))
    try:
        while loop.time() < deadline:
            done, _ = await asyncio.wait({task}, timeout=GIVE_WAY_POLL_SECONDS)
            if done:
                break
            async with ctx.sessionmaker() as db:
                pending = await queue.reply_pending(db, hold)
            if pending and task.cancel():
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                return not task.cancelled()
        await task
        return True
    finally:
        task.cancel()


async def process_one(ctx: JobContext, *, lane: Lane, owner: str) -> bool:
    """Run at most one due job from ``lane``. Returns True if a job was claimed."""
    hold = reply_hold(ctx.settings)
    async with ctx.sessionmaker() as db:
        job = await queue.claim(
            db,
            lane=lane,
            owner=owner,
            lease_seconds=ctx.settings.job_lease_seconds,
            hold=hold,
        )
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
        elif not await _run_giving_way(ctx, handler, job, hold):
            async with ctx.sessionmaker() as db:
                await queue.release(db, job)
            log.info("job gave way to a reply", extra=extra)
            return True
    except ProviderError as exc:
        if exc.retry_after is not None and job.lane != "voice":
            # The service's breaker is open (ADR 040): wait for it, without spending an attempt.
            # A reply (voice lane) fails as usual, so the learner hears about it quickly.
            async with ctx.sessionmaker() as db:
                await queue.defer(db, job, seconds=exc.retry_after, error=str(exc))
            log.warning("job deferred: circuit open", extra={**extra, "retry_after_s": exc.retry_after})
            return True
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
