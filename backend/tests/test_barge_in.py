"""Barge-in (ADR 005 slice 3): the learner speaks over a reply; only what they heard is kept as
history, the reply job stops, and the interrupting utterance can be sent at once."""

from __future__ import annotations

import asyncio
import dataclasses
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.jobs.handlers import ConversationReplyHandler
from app.jobs.queue import ClaimedJob
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.fake import FakeConversationModel, FakeSpeechSynthesizer
from app.providers.protocols import DeltaCallback
from app.providers.types import ConversationContext, ConversationReply
from tests.conftest import drain

pytestmark = pytest.mark.db

FIRST = "いらっしゃいませ。"
REST = "ご注文はお決まりですか？本日のおすすめはカレーです。"


def with_providers(ctx: Any, **providers: Any) -> Any:
    return dataclasses.replace(ctx, providers=dataclasses.replace(ctx.providers, **providers))


class GatedConversation(FakeConversationModel):
    """Streams the first sentence, then waits for ``gate`` before writing the rest."""

    def __init__(self, *, fail_after_gate: bool = False) -> None:
        super().__init__("gated")
        self.gate = asyncio.Event()
        self.fail_after_gate = fail_after_gate
        self.finished: list[bool] = []  # per call: did the stream run to the end?
        self.contexts: list[ConversationContext] = []

    async def generate(self, context: ConversationContext) -> ConversationReply:
        self._enter()
        self.contexts.append(context)
        return ConversationReply(
            text=FIRST + REST, provider="fake", model_id=self.model_id, prompt_version="p"
        )

    async def stream(self, context: ConversationContext, on_delta: DeltaCallback) -> ConversationReply:
        reply = await self.generate(context)
        call = len(self.finished)
        self.finished.append(False)
        await on_delta(FIRST)
        await on_delta(REST[0])  # a following character completes the first sentence
        await asyncio.wait_for(self.gate.wait(), 10)
        if self.fail_after_gate:
            raise ProviderError(
                ProviderErrorCode.UNAVAILABLE, role="conversation", provider="fake", message="x"
            )
        for i in range(1, len(REST), 3):
            await on_delta(REST[i : i + 3])
        self.finished[call] = True
        return reply


async def _session(api: httpx.AsyncClient) -> str:
    return str((await api.post("/api/v1/sessions", json={"scenario": "restaurant"})).json()["id"])


async def _say(api: httpx.AsyncClient, sid: str, text_: str = "メニューをください。") -> httpx.Response:
    return await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": text_},
        headers={"Idempotency-Key": f"key-{uuid.uuid4()}"},
    )


async def _first_sentence_spoken(api: httpx.AsyncClient, tid: str) -> dict[str, Any]:
    for _ in range(500):
        events: dict[str, Any] = (await api.get(f"/api/v1/turns/{tid}/events")).json()
        if events["chunks"]:
            return events
        await asyncio.sleep(0.01)
    raise AssertionError("first sentence never became playable")


async def _rows(ctx: Any, sql: str, **params: Any) -> list[Any]:
    async with ctx.sessionmaker() as db:
        return list((await db.execute(text(sql), params)).all())


async def test_interrupting_stops_the_reply_and_keeps_only_what_was_heard(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    model = GatedConversation()
    ctx = with_providers(job_ctx, conversation=model, tts=FakeSpeechSynthesizer("tts"))
    sid = await _session(api)
    tid = (await _say(api, sid)).json()["turn"]["id"]
    worker = asyncio.create_task(drain(ctx))

    events = await _first_sentence_spoken(api, tid)
    reply_id = events["reply"]["id"]
    assert events["reply"]["status"] == "processing"
    r = await api.post(f"/api/v1/turns/{reply_id}/interrupt", json={"heard_chunks": 1})
    assert r.status_code == 200, r.text
    body = r.json()
    # The answered learner turn is complete at once, so the interrupting words can be sent now,
    # even though the reply job is still running.
    assert body["turn"]["status"] == "completed"
    assert body["reply"]["interruption"] == {"heard_chunks": 1, "heard_text": FIRST}
    second = await _say(api, sid, "すみません、水をください。")
    assert second.status_code == 202, second.text

    model.gate.set()
    await worker
    await drain(ctx)  # the second turn
    assert model.finished[0] is False  # stopped reading the model's stream for the first reply

    reply = await _rows(ctx, "SELECT status, ai_text, ai_audio_status FROM turns WHERE id = :r", r=reply_id)
    assert reply == [("completed", FIRST, "ready")]  # its audio matches its (shortened) text
    assert [
        t for (t,) in await _rows(ctx, "SELECT text FROM reply_chunks WHERE turn_id = :r", r=reply_id)
    ] == [FIRST]
    # The next reply sees only what was heard, marked as cut off.
    history = model.contexts[-1].history
    assert [(t.speaker, t.text) for t in history][-2:] == [
        ("learner", "メニューをください。"),
        ("assistant", FIRST),
    ]
    assert history[-1].interrupted
    assert await _rows(ctx, "SELECT model_id FROM provider_usage_events WHERE model_id = 'barge_in'") == [
        ("barge_in",)
    ]


async def test_model_failure_after_an_interruption_keeps_the_heard_reply(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    model = GatedConversation(fail_after_gate=True)
    ctx = with_providers(job_ctx, conversation=model, tts=FakeSpeechSynthesizer("tts"))
    tid = (await _say(api, await _session(api))).json()["turn"]["id"]
    worker = asyncio.create_task(drain(ctx))
    reply_id = (await _first_sentence_spoken(api, tid))["reply"]["id"]
    assert (
        await api.post(f"/api/v1/turns/{reply_id}/interrupt", json={"heard_chunks": 1})
    ).status_code == 200
    model.gate.set()
    await worker

    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["turn"]["status"] == "completed"  # not failed: the learner was answered
    assert events["reply"]["id"] == reply_id and events["reply"]["text"] == FIRST
    assert events["reply"]["status"] == "completed" and events["done"]


async def test_rerun_finishes_an_interrupted_reply_without_calling_the_model(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    model = GatedConversation()
    ctx = with_providers(job_ctx, conversation=model, tts=FakeSpeechSynthesizer("tts"))
    tid = (await _say(api, await _session(api))).json()["turn"]["id"]
    async with ctx.sessionmaker() as db:  # a worker died mid-stream after the learner cut in
        await db.execute(
            text(
                "INSERT INTO turns (id, session_id, speaker, sequence_no, status, in_reply_to_turn_id, "
                "ai_text, ai_audio_status, ai_interrupted_at, ai_heard_chunks) SELECT gen_random_uuid(), "
                "session_id, 'assistant', sequence_no + 1, 'processing', id, :t, 'pending', now(), 1 "
                "FROM turns WHERE id = :tid"
            ),
            {"t": FIRST + "ご注", "tid": tid},
        )
        await db.execute(
            text(
                "INSERT INTO reply_chunks (id, turn_id, seq, text, audio_status) "
                "SELECT gen_random_uuid(), id, 0, :t, 'pending' FROM turns WHERE speaker='assistant'"
            ),
            {"t": FIRST},
        )
        await db.commit()
    job = ClaimedJob(
        id=uuid.uuid4(),
        kind="conversation_reply",
        lane="voice",
        attempts=2,
        max_attempts=3,
        payload={"turn_id": tid},
        lease_owner="test",
    )
    await ConversationReplyHandler().run(ctx, job)
    assert model.calls == 0
    await drain(ctx)  # speech for the finished reply
    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["reply"]["status"] == "completed" and events["reply"]["text"] == FIRST
    assert events["reply"]["audio"]["status"] == "ready" and events["turn"]["status"] == "completed"


async def test_interrupting_a_finished_reply_heard_as_one_file(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    tid = (await _say(api, sid)).json()["turn"]["id"]
    await drain(job_ctx)
    reply = (await api.get(f"/api/v1/turns/{tid}/events")).json()["reply"]
    r = await api.post(f"/api/v1/turns/{reply['id']}/interrupt", json={"heard_chunks": None})
    assert r.status_code == 200
    assert r.json()["reply"]["interruption"] == {"heard_chunks": None, "heard_text": reply["text"]}
    assert r.json()["reply"]["text"] == reply["text"]  # the reply itself is unchanged


async def test_interrupt_rules(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    first = (await _say(api, sid)).json()["turn"]["id"]
    await drain(job_ctx)
    old_reply = (await api.get(f"/api/v1/turns/{first}/events")).json()["reply"]["id"]

    learner = await api.post(f"/api/v1/turns/{first}/interrupt", json={})
    assert learner.status_code == 409 and learner.json()["error"]["code"] == "not_interruptible"
    assert (await api.post(f"/api/v1/turns/{uuid.uuid4()}/interrupt", json={})).status_code == 404
    bad = await api.post(f"/api/v1/turns/{old_reply}/interrupt", json={"heard_chunks": -1})
    assert bad.status_code == 422
    extra = await api.post(f"/api/v1/turns/{old_reply}/interrupt", json={"heard_chunks": 1, "x": 1})
    assert extra.status_code == 422
    no_origin = await api.post(
        f"/api/v1/turns/{old_reply}/interrupt", json={}, headers={"Origin": "https://evil.example"}
    )
    assert no_origin.status_code == 403

    assert (
        await api.post(f"/api/v1/turns/{old_reply}/interrupt", json={"heard_chunks": 0})
    ).status_code == 200
    again = await api.post(f"/api/v1/turns/{old_reply}/interrupt", json={"heard_chunks": 5})
    assert again.status_code == 200
    assert again.json()["reply"]["interruption"]["heard_chunks"] == 0  # the first interruption wins

    second = (await _say(api, sid, "お水もください。")).json()["turn"]["id"]
    await drain(job_ctx)
    newer = (await api.get(f"/api/v1/turns/{second}/events")).json()["reply"]["id"]
    assert newer != old_reply
    stale = await api.post(f"/api/v1/turns/{newer}/interrupt", json={})
    assert stale.status_code == 200  # the latest reply can be
    async with job_ctx.sessionmaker() as db:
        await db.execute(text("UPDATE turns SET ai_interrupted_at = NULL WHERE id = :r"), {"r": old_reply})
        await db.commit()
    older = await api.post(f"/api/v1/turns/{old_reply}/interrupt", json={})
    assert older.status_code == 409  # an older reply cannot be interrupted any more
