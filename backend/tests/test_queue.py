"""Durable job queue: dedupe, lanes, SKIP LOCKED, leases, retries (TDD §5.2)."""

from typing import Any

import pytest
from sqlalchemy import select, text

from app.db.models import Job
from app.jobs import queue
from app.jobs.queue import Lane

pytestmark = pytest.mark.db


async def _enqueue(ctx: Any, key: str, lane: Lane = "voice", **kw: Any) -> None:
    async with ctx.sessionmaker() as db:
        await queue.enqueue(
            db, kind="test", lane=lane, dedupe_key=key, payload={"k": key}, max_attempts=3, **kw
        )
        await db.commit()


async def _job(ctx: Any, key: str) -> Job:
    async with ctx.sessionmaker() as db:
        job: Job | None = await db.scalar(select(Job).where(Job.dedupe_key == key))
        assert job is not None
        return job


async def test_enqueue_is_deduplicated(job_ctx: Any) -> None:
    await _enqueue(job_ctx, "a")
    await _enqueue(job_ctx, "a")
    async with job_ctx.sessionmaker() as db:
        assert await db.scalar(text("SELECT count(*) FROM jobs")) == 1


async def test_lanes_are_separate(job_ctx: Any) -> None:
    await _enqueue(job_ctx, "analysis-job", lane="analysis")
    async with job_ctx.sessionmaker() as db:
        assert await queue.claim(db, lane="voice", owner="w", lease_seconds=60) is None
        job = await queue.claim(db, lane="analysis", owner="w", lease_seconds=60)
    assert job is not None and job.lane == "analysis"


async def test_priority_order_and_exclusive_claims(job_ctx: Any) -> None:
    await _enqueue(job_ctx, "low", priority=0)
    await _enqueue(job_ctx, "high", priority=10)
    async with job_ctx.sessionmaker() as a, job_ctx.sessionmaker() as b:
        first = await queue.claim(a, lane="voice", owner="w1", lease_seconds=60)
        second = await queue.claim(b, lane="voice", owner="w2", lease_seconds=60)
        third = await queue.claim(b, lane="voice", owner="w3", lease_seconds=60)
    assert first is not None and first.payload == {"k": "high"}
    assert second is not None and second.payload == {"k": "low"}
    assert third is None


async def test_expired_lease_is_recovered_and_late_worker_cannot_complete(job_ctx: Any) -> None:
    await _enqueue(job_ctx, "crashy")
    async with job_ctx.sessionmaker() as db:
        crashed = await queue.claim(db, lane="voice", owner="dead-worker", lease_seconds=60)
        assert crashed is not None
        await db.execute(text("UPDATE jobs SET lease_until = now() - interval '1 second'"))
        await db.commit()
        recovered = await queue.claim(db, lane="voice", owner="new-worker", lease_seconds=60)
    assert recovered is not None and recovered.id == crashed.id
    assert recovered.attempts == 2
    async with job_ctx.sessionmaker() as db:
        assert await queue.complete(db, crashed) is False  # stale owner
        assert await queue.fail(db, crashed, error="x", retryable=True, base_seconds=1) == "lost"
        assert await queue.complete(db, recovered) is True
    assert (await _job(job_ctx, "crashy")).state == "succeeded"


async def test_retry_with_backoff_then_permanent_failure(job_ctx: Any) -> None:
    await _enqueue(job_ctx, "flaky")
    for attempt in (1, 2):
        async with job_ctx.sessionmaker() as db:
            job = await queue.claim(db, lane="voice", owner="w", lease_seconds=60)
            assert job is not None and job.attempts == attempt
            assert await queue.fail(db, job, error="boom", retryable=True, base_seconds=30) == "queued"
            # Not due yet: backoff delays the next attempt.
            assert await queue.claim(db, lane="voice", owner="w", lease_seconds=60) is None
            await db.execute(text("UPDATE jobs SET run_after = now()"))
            await db.commit()
    async with job_ctx.sessionmaker() as db:
        job = await queue.claim(db, lane="voice", owner="w", lease_seconds=60)
        assert job is not None and job.attempts == 3
        assert await queue.fail(db, job, error="boom", retryable=True, base_seconds=30) == "failed"
    failed = await _job(job_ctx, "flaky")
    assert (failed.state, failed.last_error, failed.finished_at is not None) == ("failed", "boom", True)


async def test_non_retryable_fails_immediately(job_ctx: Any) -> None:
    await _enqueue(job_ctx, "bad-config")
    async with job_ctx.sessionmaker() as db:
        job = await queue.claim(db, lane="voice", owner="w", lease_seconds=60)
        assert job is not None
        assert await queue.fail(db, job, error="config", retryable=False, base_seconds=1) == "failed"


def test_backoff_is_exponential_and_capped() -> None:
    assert [queue.backoff(n, 2).total_seconds() for n in (1, 2, 3, 4)] == [2, 4, 8, 16]
    assert queue.backoff(20, 2).total_seconds() == 60
