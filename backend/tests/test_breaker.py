"""Circuit breakers (ADR 040): open after failures in a row, fail fast, one trial call after the
wait, and background jobs wait for the service without spending attempts."""

from __future__ import annotations

import dataclasses
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.db.models import Job
from app.jobs import queue, runner
from app.jobs.handlers import HANDLERS
from app.jobs.queue import Lane
from app.providers.breaker import Breaker, Breakers, CircuitOpen
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.openai_compatible import OpenAICompatibleConversationModel
from tests.test_openai_compatible import CTX, _ok


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def state(b: Breaker) -> str:
    """Read through a call: mypy would keep the property narrowed between assertions."""
    return b.state


def test_opens_after_failures_in_a_row_and_a_trial_closes_it() -> None:
    clock = Clock()
    b = Breaker("http://llm.test", failures_to_open=3, open_seconds=30, clock=clock)
    for _ in range(2):
        b.before()
        b.failure()
    b.before()
    b.success()  # a success in between resets the count
    for _ in range(3):
        b.before()
        b.failure()
    assert state(b) == "open"
    with pytest.raises(CircuitOpen) as refused:
        b.before()
    assert refused.value.retry_after == 30
    clock.now = 31
    assert state(b) == "half_open"
    b.before()  # the trial
    with pytest.raises(CircuitOpen):
        b.before()  # others still fail fast while it runs
    b.success()
    assert state(b) == "closed" and b.failures == 0


def test_a_failed_trial_opens_it_again_and_a_cancelled_one_frees_the_slot() -> None:
    clock = Clock()
    b = Breaker("http://llm.test", failures_to_open=1, open_seconds=10, clock=clock)
    b.before()
    b.failure()
    clock.now = 11
    b.before()
    b.failure()  # the trial failed: a whole new wait
    assert state(b) == "open" and b.retry_after() == 10
    clock.now = 22
    b.before()
    b.abandon()
    b.before()  # the next call may be the trial


def test_one_breaker_per_service_and_zero_turns_them_off() -> None:
    breakers = Breakers(failures_to_open=5, open_seconds=30)
    llm = breakers.for_url("http://127.0.0.1:8095/v1", "conversation")
    assert llm is breakers.for_url("http://127.0.0.1:8095/v1", "analysis")
    assert llm is not breakers.for_url("http://127.0.0.1:50021", "tts")
    assert llm is not None and llm.roles == {"conversation", "analysis"}
    assert Breakers(failures_to_open=0, open_seconds=30).for_url("http://x", "asr") is None


def _model(handler: Any, breaker: Breaker) -> OpenAICompatibleConversationModel:
    return OpenAICompatibleConversationModel(
        base_url="http://llm.test/v1",
        model_id="m",
        api_key=None,
        timeout_seconds=5,
        max_tokens=50,
        temperature=0.5,
        transport=httpx.MockTransport(handler),
        breaker=breaker,
    )


@pytest.mark.parametrize("stream", [False, True])
async def test_a_dead_model_server_is_not_called_once_the_breaker_opens(stream: bool) -> None:
    calls = 0

    def down(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("refused")

    breaker = Breaker("http://llm.test", failures_to_open=2, open_seconds=30)
    model = _model(down, breaker)

    async def call() -> object:
        if stream:

            async def ignore(_: str) -> None:
                return None

            return await model.stream(CTX, ignore)
        return await model.generate(CTX)

    for _ in range(2):
        with pytest.raises(ProviderError) as failed:
            await call()
        assert failed.value.code == ProviderErrorCode.UNAVAILABLE and failed.value.retry_after is None
    with pytest.raises(ProviderError) as refused:
        await call()
    assert calls == 2  # the third never reached the network
    assert refused.value.code == ProviderErrorCode.UNAVAILABLE and refused.value.retryable
    assert refused.value.retry_after == pytest.approx(30, abs=1)
    assert "circuit open" in str(refused.value)


async def test_errors_about_the_request_do_not_trip_it() -> None:
    breaker = Breaker("http://llm.test", failures_to_open=1, open_seconds=30)
    model = _model(lambda r: httpx.Response(400, json={"error": "too long"}), breaker)
    for _ in range(3):
        with pytest.raises(ProviderError) as failed:
            await model.generate(CTX)
        assert failed.value.code == ProviderErrorCode.CONFIGURATION_ERROR
    assert state(breaker) == "closed"
    ok = _model(lambda r: httpx.Response(200, json=_ok()), breaker)
    assert (await ok.generate(CTX)).text


class _Refused:
    """A handler whose service's breaker is open."""

    def __init__(self) -> None:
        self.failed: list[str] = []

    async def run(self, ctx: Any, job: Any) -> None:
        error = ProviderError(ProviderErrorCode.UNAVAILABLE, role="analysis", provider="p", message="open")
        error.retry_after = 30.0
        raise error

    async def on_permanent_failure(self, ctx: Any, job: Any, error_code: str) -> None:
        self.failed.append(error_code)


@pytest.mark.db
async def test_background_jobs_wait_for_the_service_without_spending_attempts(
    job_ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    handler = _Refused()
    monkeypatch.setitem(HANDLERS, "test_refused", handler)
    lanes: tuple[tuple[str, Lane], ...] = (("bg", "analysis"), ("reply", "voice"))
    for key, lane in lanes:
        async with job_ctx.sessionmaker() as db:
            await queue.enqueue(
                db, kind="test_refused", lane=lane, dedupe_key=key, payload={}, max_attempts=1
            )
            await db.commit()
        assert await runner.process_one(job_ctx, lane=lane, owner="w")
    async with job_ctx.sessionmaker() as db:
        jobs = {j.dedupe_key: j for j in (await db.scalars(select(Job))).all()}
        waited = (jobs["bg"].run_after - jobs["bg"].updated_at).total_seconds()
    assert (jobs["bg"].state, jobs["bg"].attempts) == ("queued", 0)
    assert 29 <= waited <= 31 and "open" in (jobs["bg"].last_error or "")
    # A reply is not held back: the learner hears about it at once.
    assert jobs["reply"].state == "failed" and handler.failed == ["unavailable"]


async def test_readiness_reports_breakers_by_role_not_address(client_factory: Any) -> None:
    async with client_factory(
        conversation_provider="openai_compatible",
        conversation_base_url="http://10.9.8.7:8095/v1",
        conversation_model="m",
    ) as client:
        r = await client.get("/health/ready")
    breakers = r.json()["breakers"]
    assert {"roles": ["conversation"], "state": "closed", "failures": 0} in breakers
    assert "10.9.8.7" not in r.text


class _Unreachable(_Refused):
    """A handler whose service refuses connections; its breaker has not opened yet."""

    async def run(self, ctx: Any, job: Any) -> None:
        raise ProviderError(ProviderErrorCode.UNAVAILABLE, role="analysis", provider="p", message="refused")


@pytest.mark.db
async def test_background_jobs_wait_out_an_unreachable_service_but_not_forever(
    job_ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Before the breaker opens, a refused connection also costs a background job no attempt
    (PA3 injection 1 lost one analysis this way). Past ``background_wait_max_seconds`` the job
    fails as usual, so a dead service cannot keep it queued forever."""
    handler = _Unreachable()
    monkeypatch.setitem(HANDLERS, "test_unreachable", handler)
    old = dataclasses.replace(
        job_ctx, settings=job_ctx.settings.model_copy(update={"background_wait_max_seconds": 0.001})
    )
    lane: Lane = "analysis"
    for key, ctx in (("young", job_ctx), ("old", old)):
        async with job_ctx.sessionmaker() as db:
            await queue.enqueue(
                db, kind="test_unreachable", lane=lane, dedupe_key=key, payload={}, max_attempts=1
            )
            await db.commit()
        assert await runner.process_one(ctx, lane=lane, owner="w")
    async with job_ctx.sessionmaker() as db:
        jobs = {j.dedupe_key: j for j in (await db.scalars(select(Job))).all()}
    young = jobs["young"]
    assert (young.state, young.attempts) == ("queued", 0)
    assert 4 <= (young.run_after - young.updated_at).total_seconds() <= 6
    assert jobs["old"].state == "failed" and handler.failed == ["unavailable"]
