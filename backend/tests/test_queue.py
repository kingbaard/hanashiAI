"""Durable job queue: dedupe, lanes, SKIP LOCKED, leases, retries (TDD §5.2)."""

import asyncio
import dataclasses
from typing import Any

import pytest
from sqlalchemy import select, text

from app.db.models import Job
from app.jobs import queue, runner
from app.jobs.handlers import HANDLERS
from app.jobs.hold import ANALYSIS_KINDS, REPLY_KINDS, SCENE_KINDS, reply_hold
from app.jobs.queue import NO_HOLD, Hold, Lane
from tests.conftest import make_settings

pytestmark = pytest.mark.db

HOLD = Hold(kinds=("analyze_reply",), while_kinds=("transcribe_turn", "conversation_reply"), max_seconds=10)


async def _enqueue(ctx: Any, key: str, lane: Lane = "voice", kind: str = "test", **kw: Any) -> None:
    async with ctx.sessionmaker() as db:
        await queue.enqueue(
            db, kind=kind, lane=lane, dedupe_key=key, payload={"k": key}, max_attempts=3, **kw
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


async def _claim_held(ctx: Any, lane: Lane = "analysis", hold: Hold = HOLD) -> str | None:
    async with ctx.sessionmaker() as db:
        job = await queue.claim(db, lane=lane, owner="w", lease_seconds=60, hold=hold)
    return None if job is None else job.payload["k"]


@pytest.mark.parametrize("kind", ["transcribe_turn", "conversation_reply"])
async def test_analysis_waits_while_a_reply_is_queued_or_running(job_ctx: Any, kind: str) -> None:
    await _enqueue(job_ctx, "reply", kind=kind)
    await _enqueue(job_ctx, "analysis", lane="analysis", kind="analyze_reply")
    assert await _claim_held(job_ctx) is None  # reply queued
    async with job_ctx.sessionmaker() as db:
        reply = await queue.claim(db, lane="voice", owner="w", lease_seconds=60, hold=HOLD)
        assert reply is not None  # the reply itself is never held
    assert await _claim_held(job_ctx) is None  # reply running
    async with job_ctx.sessionmaker() as db:
        assert await queue.complete(db, reply)
    assert await _claim_held(job_ctx) == "analysis"
    assert (await _job(job_ctx, "analysis")).attempts == 1  # waiting used no attempt


async def test_hold_is_bounded(job_ctx: Any) -> None:
    await _enqueue(job_ctx, "reply", kind="conversation_reply")
    await _enqueue(job_ctx, "analysis", lane="analysis", kind="analyze_reply")
    async with job_ctx.sessionmaker() as db:
        await db.execute(text("UPDATE jobs SET run_after = now() - interval '11 s' WHERE lane = 'analysis'"))
        await db.commit()
    assert await _claim_held(job_ctx) == "analysis"


async def test_only_listed_jobs_wait_and_only_for_replies(job_ctx: Any) -> None:
    await _enqueue(job_ctx, "audio", kind="synthesize_reply")  # no language model involved
    await _enqueue(job_ctx, "analysis", lane="analysis", kind="analyze_reply")
    assert await _claim_held(job_ctx) == "analysis"
    await _enqueue(job_ctx, "reply", kind="conversation_reply")
    await _enqueue(job_ctx, "held", lane="analysis", kind="analyze_reply", priority=5)
    await _enqueue(job_ctx, "purge", lane="analysis", kind="purge_session")
    assert await _claim_held(job_ctx) == "purge"  # a held job does not block the one behind it
    assert await _claim_held(job_ctx, hold=NO_HOLD) == "held"


@pytest.mark.parametrize(
    "stalled",
    [
        "state = 'queued', run_after = now() + interval '30 s'",  # waiting for its retry
        "state = 'running', lease_until = now() - interval '1 s'",  # its worker crashed
        "state = 'failed'",
    ],
)
async def test_a_stalled_reply_holds_nothing(job_ctx: Any, stalled: str) -> None:
    await _enqueue(job_ctx, "reply", kind="conversation_reply")
    await _enqueue(job_ctx, "analysis", lane="analysis", kind="analyze_reply")
    async with job_ctx.sessionmaker() as db:
        await db.execute(text(f"UPDATE jobs SET {stalled} WHERE lane = 'voice'"))  # noqa: S608
        await db.commit()
    assert await _claim_held(job_ctx) == "analysis"


def test_hold_applies_to_roles_on_the_conversation_server(tmp_path: Any) -> None:
    local = {
        "conversation_provider": "openai_compatible",
        "conversation_base_url": "http://127.0.0.1:11434/v1",
        "analysis_provider": "openai_compatible",
        "analysis_base_url": "http://localhost:11434/v1/",
        "scene_manager_provider": "openai_compatible",
        "scene_manager_base_url": "http://127.0.0.1:11434/v1",
    }
    hold = reply_hold(make_settings(tmp_path, **local))
    assert hold.kinds == ANALYSIS_KINDS + SCENE_KINDS and hold.while_kinds == REPLY_KINDS
    assert "manage_scene" not in hold.kinds
    hosted = {**local, "analysis_base_url": "https://llm.example/v1"}
    assert reply_hold(make_settings(tmp_path, **hosted)).kinds == SCENE_KINDS
    assert reply_hold(make_settings(tmp_path, **local, worker_reply_hold_seconds=0)) == NO_HOLD
    assert reply_hold(make_settings(tmp_path)) == NO_HOLD  # fake providers share nothing


class _SlowHandler:
    """Takes ``seconds`` to finish and counts its starts and finishes."""

    def __init__(self, seconds: float) -> None:
        self.seconds, self.started, self.finished = seconds, 0, 0

    async def run(self, ctx: Any, job: Any) -> None:
        self.started += 1
        await asyncio.sleep(self.seconds)
        self.finished += 1

    async def on_permanent_failure(self, ctx: Any, job: Any, error_code: str) -> None:
        raise AssertionError("giving way is not a failure")


@pytest.fixture
def slow_analysis(monkeypatch: pytest.MonkeyPatch) -> _SlowHandler:
    handler = _SlowHandler(0.5)
    monkeypatch.setitem(HANDLERS, "analyze_reply", handler)
    monkeypatch.setattr(runner, "reply_hold", lambda settings: HOLD)
    return handler


async def _enqueue_analysis(ctx: Any) -> None:
    async with ctx.sessionmaker() as db:
        await queue.enqueue(
            db, kind="analyze_reply", lane="analysis", dedupe_key="analysis", payload={}, max_attempts=3
        )
        await db.commit()


async def test_running_analysis_gives_way_to_a_reply_and_is_redone(
    job_ctx: Any, slow_analysis: _SlowHandler
) -> None:
    await _enqueue_analysis(job_ctx)
    due = (await _job(job_ctx, "analysis")).run_after
    task = asyncio.create_task(runner.process_one(job_ctx, lane="analysis", owner="w"))
    await asyncio.sleep(0.1)
    await _enqueue(job_ctx, "reply", kind="conversation_reply")
    assert await task
    job = await _job(job_ctx, "analysis")
    assert (slow_analysis.started, slow_analysis.finished) == (1, 0)
    assert (job.state, job.attempts, job.run_after, job.lease_owner) == ("queued", 0, due, None)
    assert not await runner.process_one(job_ctx, lane="analysis", owner="w")  # still held

    async with job_ctx.sessionmaker() as db:
        reply = await queue.claim(db, lane="voice", owner="v", lease_seconds=60)
        assert reply is not None and await queue.complete(db, reply)
    assert await runner.process_one(job_ctx, lane="analysis", owner="w")
    assert (slow_analysis.started, slow_analysis.finished) == (2, 1)
    assert (await _job(job_ctx, "analysis")).state == "succeeded"


async def test_analysis_that_gave_way_long_enough_is_not_stopped(
    job_ctx: Any, slow_analysis: _SlowHandler
) -> None:
    await _enqueue_analysis(job_ctx)
    await _enqueue(job_ctx, "reply", kind="conversation_reply")
    async with job_ctx.sessionmaker() as db:
        await db.execute(text("UPDATE jobs SET run_after = now() - interval '11 s' WHERE lane = 'analysis'"))
        await db.commit()
    assert await runner.process_one(job_ctx, lane="analysis", owner="w")
    assert (slow_analysis.started, slow_analysis.finished) == (1, 1)


async def test_release_needs_the_lease(job_ctx: Any) -> None:
    await _enqueue(job_ctx, "a")
    async with job_ctx.sessionmaker() as db:
        job = await queue.claim(db, lane="voice", owner="w", lease_seconds=60)
        assert job is not None
        assert not await queue.release(db, dataclasses.replace(job, lease_owner="other"))
        assert await queue.release(db, job)
