"""M2 exit tests: worker pipeline, multi-turn context, failure isolation, crash recovery."""

import dataclasses
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.jobs.handlers import ConversationReplyHandler
from app.jobs.queue import ClaimedJob
from app.providers.errors import ProviderErrorCode
from app.providers.fake import FakeAnalysisModel, FakeConversationModel
from app.providers.types import ConversationContext, ConversationReply
from tests.conftest import drain

pytestmark = pytest.mark.db


class RecordingConversation(FakeConversationModel):
    def __init__(self, model_id: str = "recording-conv", **kw: Any) -> None:
        super().__init__(model_id, **kw)
        self.contexts: list[ConversationContext] = []

    async def generate(self, context: ConversationContext) -> ConversationReply:
        self.contexts.append(context)
        return await super().generate(context)


def with_providers(ctx: Any, **providers: Any) -> Any:
    return dataclasses.replace(ctx, providers=dataclasses.replace(ctx.providers, **providers))


async def _session(api: httpx.AsyncClient, **body: Any) -> str:
    r = await api.post("/api/v1/sessions", json=body or {"scenario": "restaurant"})
    return str(r.json()["id"])


async def _say(api: httpx.AsyncClient, sid: str, text_: str) -> str:
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": text_},
        headers={"Idempotency-Key": f"key-{uuid.uuid4()}"},
    )
    assert r.status_code == 202, r.text
    return str(r.json()["turn"]["id"])


async def test_multi_turn_conversation_in_order_with_bounded_context(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    conv = RecordingConversation()
    ctx = with_providers(job_ctx, conversation=conv)
    sid = await _session(api, scenario="work_school", register="formal")
    lines = ["おはようございます。", "今日の会議は何時ですか。", "資料を準備します。"]
    for line in lines:
        tid = await _say(api, sid, line)
        await drain(ctx)
        events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
        assert events["done"] and events["turn"]["status"] == "completed"
        assert events["reply"]["in_reply_to_turn_id"] == tid

    # Survives reload: the persisted list is the full conversation in order.
    turns = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert [t["sequence_no"] for t in turns] == [1, 2, 3, 4, 5, 6]
    assert [t["speaker"] for t in turns] == ["learner", "assistant"] * 3
    assert [t["text"] for t in turns[::2]] == lines
    assert turns[1]["model"] == {
        "provider": "fake",
        "model_id": "recording-conv",
        "prompt_version": "fake-prompt-0",
    }
    assert (await api.get(f"/api/v1/sessions/{sid}")).json()["turn_count"] == 6

    # Scenario/register follow the session; history grows with prior exchanges.
    last = conv.contexts[-1]
    assert (last.scenario, last.target_register, last.learner_text_source) == (
        "work_school",
        "formal",
        "confirmed",
    )
    assert [t.text for t in last.history[::2]] == lines[:2]
    assert last.learner_text == lines[2]


async def test_history_is_bounded(api: httpx.AsyncClient, job_ctx: Any) -> None:
    conv = RecordingConversation()
    ctx = with_providers(job_ctx, conversation=conv)
    ctx = dataclasses.replace(ctx, settings=ctx.settings.model_copy(update={"conversation_history_turns": 2}))
    sid = await _session(api)
    for line in ["一", "二", "三"]:
        await _say(api, sid, line)
        await drain(ctx)
    assert len(conv.contexts[-1].history) == 2
    assert conv.contexts[-1].history[0].text == "二"


def test_history_fits_its_budget_and_moves_its_start_in_blocks() -> None:
    from app.providers.types import ConversationTurn
    from app.services.turns import fit_history

    def turns(first: int, last: int, size: int = 10) -> list[tuple[int, ConversationTurn]]:
        return [(n, ConversationTurn(speaker="learner", text="あ" * size)) for n in range(first, last + 1)]

    whole = turns(1, 30)  # 300 characters
    assert len(fit_history(whole, None)) == 30 and len(fit_history(whole, 300)) == 30
    # Over budget: the start jumps to the next block boundary (sequence 10, 20…), not one turn on.
    assert len(fit_history(whole, 290)) == 21  # from sequence 10
    assert len(fit_history(turns(1, 31), 290)) == 22  # one more turn: the start stays put
    assert len(fit_history(turns(1, 40), 290)) == 21  # until it must move again, to 20
    # A block too long for the budget: the oldest turns go one by one.
    long = turns(1, 3, size=100)
    assert len(fit_history(long, 150)) == 1
    scene = [(1, ConversationTurn(speaker="assistant", text="はい", narration="い" * 50))]
    assert fit_history(scene, 40) == []  # scene lines count too


async def test_the_partner_hears_the_whole_session_within_the_budget(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    conv = RecordingConversation()
    ctx = with_providers(job_ctx, conversation=conv)
    sid = await _session(api)
    for n in range(12):  # 24 turns and more: beyond the old fixed 20
        await _say(api, sid, f"話{n}")
        await drain(ctx)
    assert conv.contexts[-1].history[0].text == "話0"
    tight = ctx.settings.model_copy(update={"conversation_history_chars": 200})
    ctx = dataclasses.replace(ctx, settings=tight)
    await _say(api, sid, "最後")
    await drain(ctx)
    assert sum(len(t.text) for t in conv.contexts[-1].history) <= 200
    assert conv.contexts[-1].history[0].text != "話0"


async def test_analysis_outage_does_not_block_reply(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """FR-113 / NFR-09: analysis lane failing does not affect the conversation lane."""
    analysis = FakeAnalysisModel("analysis-down", fail_with=ProviderErrorCode.TIMEOUT)
    ctx = with_providers(job_ctx, analysis=analysis)
    sid = await _session(api)
    tid = await _say(api, sid, "メニューをください。")

    assert await drain(ctx, "voice") == 1  # the streamed reply (text and speech); analysis has its own lane
    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["turn"]["status"] == "completed" and events["reply"]["text"]

    await drain(ctx, "analysis")
    assert analysis.calls == 3  # bounded retries, then gives up
    async with ctx.sessionmaker() as db:
        assert await db.scalar(text("SELECT state FROM jobs WHERE kind = 'analyze_reply'")) == "failed"
        stages = (
            await db.execute(
                text("SELECT stage, status, error_code FROM provider_usage_events ORDER BY created_at")
            )
        ).all()
    assert ("conversation", "ok", None) in stages
    assert stages.count(("analysis", "error", "timeout")) == 3
    # The learner turn is untouched by the analysis failure.
    assert (await api.get(f"/api/v1/turns/{tid}/events")).json()["turn"]["status"] == "completed"


async def test_analysis_success_is_recorded_and_stored_for_its_revision(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _session(api)
    await _say(api, sid, "昨日、友達に映画を見ました。")
    await drain(job_ctx, "analysis")
    async with job_ctx.sessionmaker() as db:
        assert await db.scalar(text("SELECT state FROM jobs WHERE kind = 'analyze_reply'")) == "succeeded"
        assert (
            await db.scalar(
                text("SELECT count(*) FROM provider_usage_events WHERE stage = 'analysis' AND status = 'ok'")
            )
            == 1
        )
        run = (await db.execute(text("SELECT revision_no, state, prompt_version FROM analysis_runs"))).one()
        assert tuple(run) == (1, "completed", "fake-prompt-0")


async def test_changing_analysis_model_does_not_change_conversation_model(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    ctx = with_providers(job_ctx, analysis=FakeAnalysisModel("analysis-strong-v2"))
    sid = await _session(api)
    tid = await _say(api, sid, "こんにちは。")
    await drain(ctx)
    reply = (await api.get(f"/api/v1/turns/{tid}/events")).json()["reply"]
    assert reply["model"]["model_id"] == ctx.settings.conversation_model == "fake-conversation-v1"


async def test_transient_provider_error_is_retried(api: httpx.AsyncClient, job_ctx: Any) -> None:
    class FlakyOnce(FakeConversationModel):
        async def generate(self, context: ConversationContext) -> ConversationReply:
            self.fail_with = ProviderErrorCode.UNAVAILABLE if self.calls == 0 else None
            return await super().generate(context)

    conv = FlakyOnce("flaky")
    ctx = with_providers(job_ctx, conversation=conv)
    sid = await _session(api)
    tid = await _say(api, sid, "こんにちは。")
    await drain(ctx)
    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert conv.calls == 2
    assert events["turn"]["status"] == "completed" and events["reply"] is not None


@pytest.mark.parametrize(
    ("code", "calls"), [(ProviderErrorCode.CONFIGURATION_ERROR, 1), (ProviderErrorCode.UNAVAILABLE, 3)]
)
async def test_permanent_failure_marks_turn_failed_and_allows_next_turn(
    api: httpx.AsyncClient, job_ctx: Any, code: ProviderErrorCode, calls: int
) -> None:
    conv = FakeConversationModel("broken", fail_with=code)
    ctx = with_providers(job_ctx, conversation=conv)
    sid = await _session(api)
    tid = await _say(api, sid, "こんにちは。")
    await drain(ctx)
    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert conv.calls == calls
    assert events["done"] and events["reply"] is None
    assert events["turn"]["status"] == "failed"
    assert events["turn"]["error"]["code"] == code.value
    # The learner can continue: a failed turn does not block the session.
    await _say(api, sid, "もう一度。")
    healthy = with_providers(job_ctx, conversation=RecordingConversation())
    await drain(healthy)
    turns = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert [(t["sequence_no"], t["speaker"], t["status"]) for t in turns] == [
        (1, "learner", "failed"),
        (2, "learner", "completed"),
        (3, "assistant", "completed"),
    ]
    # The failed turn is not sent to the model as conversation history.
    assert healthy.providers.conversation.contexts[-1].history == ()


async def test_rerunning_a_completed_reply_job_creates_no_duplicate(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    """Crash after commit but before the job was marked done: re-run is a no-op."""
    conv = RecordingConversation()
    ctx = with_providers(job_ctx, conversation=conv)
    sid = await _session(api)
    tid = await _say(api, sid, "こんにちは。")
    await drain(ctx)
    job = ClaimedJob(
        id=uuid.uuid4(),
        kind="conversation_reply",
        lane="voice",
        attempts=2,
        max_attempts=3,
        payload={"turn_id": tid},
        lease_owner="restarted",
    )
    await ConversationReplyHandler().run(ctx, job)
    assert len(conv.contexts) == 1  # model not called again
    turns = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert [t["speaker"] for t in turns] == ["learner", "assistant"]


async def test_worker_crash_mid_job_is_recovered_after_lease_expiry(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    from app.jobs import queue

    sid = await _session(api)
    tid = await _say(api, sid, "こんにちは。")
    async with job_ctx.sessionmaker() as db:  # a worker claims the job and dies
        assert await queue.claim(db, lane="voice", owner="crashed", lease_seconds=60) is not None
    assert await drain(job_ctx) == 0  # leased: nobody else may take it
    async with job_ctx.sessionmaker() as db:
        await db.execute(text("UPDATE jobs SET lease_until = now() - interval '1 second'"))
        await db.commit()
    assert await drain(job_ctx) == 1  # the recovered reply job (streams text and speech)
    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["turn"]["status"] == "completed" and events["reply"] is not None


async def test_usage_events_hold_no_content(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    await _say(api, sid, "秘密の内容です。")
    await drain(job_ctx)
    async with job_ctx.sessionmaker() as db:
        rows = (
            (await db.execute(text("SELECT row_to_json(e)::text FROM provider_usage_events e")))
            .scalars()
            .all()
        )
    assert rows and not any("秘密" in r for r in rows)
