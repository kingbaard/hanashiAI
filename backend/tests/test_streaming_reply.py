"""Streamed replies (ADR 005 slice 2): sentences persisted and spoken while the model writes,
partial replies discarded on failure, live delivery over Server-Sent Events, worker wake-up."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
import wave
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.jobs.handlers import ConversationReplyHandler
from app.jobs.queue import ClaimedJob, enqueue
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.fake import FakeConversationModel, FakeSpeechSynthesizer
from app.providers.protocols import DeltaCallback
from app.providers.types import ConversationContext, ConversationReply, SynthesizedAudio
from app.worker import listen_for_jobs
from tests.conftest import drain

pytestmark = pytest.mark.db

REPLY = "いらっしゃいませ。ご注文はお決まりですか？本日のおすすめはカレーです。"
SENTENCES = ["いらっしゃいませ。", "ご注文はお決まりですか？", "本日のおすすめはカレーです。"]


def with_providers(ctx: Any, **providers: Any) -> Any:
    return dataclasses.replace(ctx, providers=dataclasses.replace(ctx.providers, **providers))


class ScriptedConversation(FakeConversationModel):
    """Streams ``text`` in small pieces; optionally fails after ``fail_after`` characters."""

    def __init__(self, text_: str = REPLY, *, fail_after: int | None = None) -> None:
        super().__init__("scripted")
        self.text = text_
        self.fail_after = fail_after

    async def generate(self, context: ConversationContext) -> ConversationReply:
        self._enter()
        return ConversationReply(text=self.text, provider="fake", model_id=self.model_id, prompt_version="p")

    async def stream(self, context: ConversationContext, on_delta: DeltaCallback) -> ConversationReply:
        reply = await self.generate(context)
        for i in range(0, len(self.text), 3):
            if self.fail_after is not None and i >= self.fail_after:
                raise ProviderError(
                    ProviderErrorCode.UNAVAILABLE, role="conversation", provider="fake", message="cut"
                )
            await on_delta(self.text[i : i + 3])
            await asyncio.sleep(0)
        return reply


class FlakyTts(FakeSpeechSynthesizer):
    """Fails from the ``fail_on``-th call (1-based) onwards."""

    def __init__(self, fail_on: int) -> None:
        super().__init__("flaky")
        self.fail_on = fail_on
        self.texts: list[str] = []

    async def synthesize(self, text_: str, *, voice: str) -> SynthesizedAudio:
        self.texts.append(text_)
        if len(self.texts) >= self.fail_on:
            raise ProviderError(ProviderErrorCode.TIMEOUT, role="tts", provider="fake", message="slow")
        return await super().synthesize(text_, voice=voice)


class RecordingTts(FakeSpeechSynthesizer):
    def __init__(self) -> None:
        super().__init__("recording-tts")
        self.texts: list[str] = []

    async def synthesize(self, text_: str, *, voice: str) -> SynthesizedAudio:
        self.texts.append(text_)
        return await super().synthesize(text_, voice=voice)


async def _session(api: httpx.AsyncClient) -> str:
    return str((await api.post("/api/v1/sessions", json={"scenario": "restaurant"})).json()["id"])


async def _say(api: httpx.AsyncClient, sid: str, text_: str = "メニューをください。") -> str:
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": text_},
        headers={"Idempotency-Key": f"key-{uuid.uuid4()}"},
    )
    assert r.status_code == 202, r.text
    return str(r.json()["turn"]["id"])


def _files(tmp_path: Path) -> list[Path]:
    return [p for p in (tmp_path / "audio").rglob("*") if p.is_file()]


def _frames(data: bytes) -> int:
    with wave.open(BytesIO(data)) as w:
        return int(w.getnframes())


async def _rows(ctx: Any, sql: str) -> list[Any]:
    async with ctx.sessionmaker() as db:
        return list((await db.execute(text(sql))).all())


def _events(body: str) -> list[tuple[str, str | None, Any]]:
    """(event, id, data) of an SSE body; comments and retry hints are skipped."""
    out = []
    for block in body.split("\n\n"):
        fields: dict[str, str] = {}
        for line in block.splitlines():
            if line.startswith(":") or ":" not in line:
                continue
            name, _, value = line.partition(":")
            fields[name] = value.removeprefix(" ")
        if "event" in fields:
            out.append((fields["event"], fields.get("id"), json.loads(fields["data"])))
    return out


async def test_reply_is_persisted_and_spoken_sentence_by_sentence(
    api: httpx.AsyncClient, job_ctx: Any, tmp_path: Path
) -> None:
    tts = RecordingTts()
    ctx = with_providers(job_ctx, conversation=ScriptedConversation(), tts=tts)
    tid = await _say(api, await _session(api))

    assert await drain(ctx) == 1  # one job: text and speech
    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["done"] and events["turn"]["status"] == "completed"
    reply = events["reply"]
    assert reply["status"] == "completed" and reply["text"] == REPLY
    assert [c["text"] for c in events["chunks"]] == SENTENCES
    assert [c["seq"] for c in events["chunks"]] == [0, 1, 2]
    assert tts.texts == SENTENCES  # each sentence spoken once, in order; no extra full synthesis

    # Each sentence is playable on its own (owner-checked, same-origin).
    sizes = []
    for chunk in events["chunks"]:
        assert chunk["status"] == "ready" and chunk["reply_id"] == reply["id"] and chunk["duration_ms"] > 0
        audio = await api.get(chunk["url"])
        assert audio.status_code == 200 and audio.headers["content-type"] == "audio/wav"
        sizes.append(_frames(audio.content))
    # The reply's single audio file is the sentences joined, for replay and export.
    full = await api.get(reply["audio"]["url"])
    assert reply["audio"]["status"] == "ready" and _frames(full.content) == sum(sizes)
    assert len(_files(tmp_path)) == len(SENTENCES) + 1

    stages = {m for (m,) in await _rows(ctx, "SELECT model_id FROM provider_usage_events WHERE stage='turn'")}
    assert {"llm_first_sentence", "accepted_to_first_audio", "accepted_to_audio_ready"} <= stages
    tts_events = await _rows(ctx, "SELECT status FROM provider_usage_events WHERE stage='tts'")
    assert len(tts_events) == len(SENTENCES)


async def test_laughter_marks_are_laughed_but_kept_in_the_transcript(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    tts = RecordingTts()
    ctx = with_providers(
        job_ctx, conversation=ScriptedConversation("それはすごいね（笑）。行こう！"), tts=tts
    )
    tid = await _say(api, await _session(api))
    await drain(ctx)
    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["reply"]["text"] == "それはすごいね（笑）。行こう！"
    assert tts.texts == ["それはすごいね、あははっ。", "行こう！"]


async def test_unpunctuated_reply_is_still_spoken(api: httpx.AsyncClient, job_ctx: Any) -> None:
    ctx = with_providers(job_ctx, conversation=ScriptedConversation("はい"), tts=RecordingTts())
    tid = await _say(api, await _session(api))
    await drain(ctx)
    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert [c["text"] for c in events["chunks"]] == ["はい"]
    assert events["reply"]["audio"]["status"] == "ready"


async def test_tts_failure_mid_stream_keeps_text_and_offers_retry_speech(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    tts = FlakyTts(fail_on=2)
    ctx = with_providers(job_ctx, conversation=ScriptedConversation(), tts=tts)
    tid = await _say(api, await _session(api))
    await drain(ctx)

    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["done"] and events["turn"]["status"] == "completed"
    reply = events["reply"]
    assert reply["status"] == "completed" and reply["text"] == REPLY  # text is never lost
    assert [c["status"] for c in events["chunks"]] == ["ready", "failed", "failed"]
    assert reply["audio"]["status"] == "failed" and reply["audio"]["error"]["code"] == "timeout"
    assert tts.texts == SENTENCES[:2]  # stops calling TTS after the first failure

    retried = await api.post(f"/api/v1/turns/{reply['id']}/retry")
    assert retried.status_code == 200, retried.text
    await drain(with_providers(ctx, tts=RecordingTts()))
    again = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert again["reply"]["id"] == reply["id"] and again["reply"]["audio"]["status"] == "ready"


async def test_llm_failure_mid_stream_discards_partial_reply(
    api: httpx.AsyncClient, job_ctx: Any, tmp_path: Path
) -> None:
    broken = ScriptedConversation(fail_after=15)  # after the first sentence was spoken
    ctx = with_providers(job_ctx, conversation=broken, tts=RecordingTts())
    tid = await _say(api, await _session(api))
    await drain(ctx)

    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["done"] and events["turn"]["status"] == "failed" and events["turn"]["retryable"]
    assert events["reply"] is None and events["chunks"] == []
    assert await _rows(ctx, "SELECT id FROM turns WHERE speaker='assistant'") == []
    assert await _rows(ctx, "SELECT id FROM reply_chunks") == []
    assert _files(tmp_path) == []  # no orphaned sentence audio

    assert (await api.post(f"/api/v1/turns/{tid}/retry")).status_code == 200
    await drain(with_providers(ctx, conversation=ScriptedConversation()))
    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["reply"]["status"] == "completed" and len(events["chunks"]) == 3


async def test_rerun_discards_interrupted_reply_and_never_touches_a_completed_one(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    ctx = with_providers(job_ctx, conversation=ScriptedConversation(), tts=RecordingTts())
    tid = await _say(api, await _session(api))
    async with ctx.sessionmaker() as db:  # simulate a worker that died mid-stream
        await db.execute(
            text(
                "INSERT INTO turns (id, session_id, speaker, sequence_no, status, in_reply_to_turn_id, "
                "ai_text, ai_audio_status) SELECT gen_random_uuid(), session_id, 'assistant', "
                "sequence_no + 1, 'processing', id, 'いらっ', 'pending' FROM turns WHERE id = :t"
            ),
            {"t": tid},
        )
        await db.execute(
            text(
                "INSERT INTO reply_chunks (id, turn_id, seq, text, audio_status) "
                "SELECT gen_random_uuid(), id, 0, 'いらっ', 'pending' FROM turns WHERE speaker='assistant'"
            )
        )
        await db.commit()
    (stale,) = await _rows(ctx, "SELECT id FROM turns WHERE speaker='assistant'")

    job = ClaimedJob(
        id=uuid.uuid4(),
        kind="conversation_reply",
        lane="voice",
        attempts=1,
        max_attempts=3,
        payload={"turn_id": tid},
        lease_owner="test",
    )
    await ConversationReplyHandler().run(ctx, job)
    (fresh,) = await _rows(ctx, "SELECT id FROM turns WHERE speaker='assistant'")
    assert fresh[0] != stale[0]  # regenerated with a new id
    chunk_texts = await _rows(ctx, "SELECT text FROM reply_chunks ORDER BY seq")
    assert [t for (t,) in chunk_texts] == SENTENCES

    calls = ctx.providers.conversation.calls
    await ConversationReplyHandler().run(ctx, job)  # a duplicate run after completion
    assert ctx.providers.conversation.calls == calls  # no new LLM call
    assert await _rows(ctx, "SELECT id FROM turns WHERE speaker='assistant'") == [fresh]


async def test_event_stream_delivers_turn_reply_chunks_and_done(api: httpx.AsyncClient, job_ctx: Any) -> None:
    ctx = with_providers(job_ctx, conversation=ScriptedConversation(), tts=RecordingTts())
    tid = await _say(api, await _session(api))

    async def watch() -> httpx.Response:
        return await api.get(f"/api/v1/turns/{tid}/stream")

    response, _ = await asyncio.gather(watch(), drain(ctx))
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache, no-transform"
    events = _events(response.text)
    names = [e for e, _, _ in events]
    assert names[0] == "turn" and names[-1] == "done"
    chunks = [(i, d) for e, i, d in events if e == "chunk"]
    assert [d["text"] for _, d in chunks] == SENTENCES
    reply_id = events[-1][2]["reply"]["id"]
    assert [i for i, _ in chunks] == [f"{reply_id}:{n}" for n in range(3)]
    assert events[-1][2]["done"] and events[-1][2]["reply"]["text"] == REPLY

    resumed = await api.get(f"/api/v1/turns/{tid}/stream", headers={"Last-Event-ID": f"{reply_id}:1"})
    assert [d["seq"] for e, _, d in _events(resumed.text) if e == "chunk"] == [2]


async def test_event_stream_and_chunk_audio_are_owner_checked(api: httpx.AsyncClient) -> None:
    missing = uuid.uuid4()
    r = await api.get(f"/api/v1/turns/{missing}/stream")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")
    assert (await api.get(f"/api/v1/turns/{missing}/chunks/0/audio")).status_code == 404
    assert (await api.get(f"/api/v1/turns/{missing}/chunks/-1/audio")).status_code == 422


async def test_event_stream_gives_up_after_max_duration(client_factory: Any, migrated_db_url: str) -> None:
    async with client_factory(
        database_url=migrated_db_url, stream_max_seconds=10, stream_poll_ms=2000
    ) as api:
        api.headers["Origin"] = "http://localhost:8080"
        tid = await _say(api, await _session(api))
        app = api._transport.app
        app.state.settings = app.state.settings.model_copy(update={"stream_max_seconds": 0})
        events = _events((await api.get(f"/api/v1/turns/{tid}/stream")).text)
    assert [e for e, _, _ in events] == ["turn", "timeout"]  # browser falls back to polling


async def test_enqueue_wakes_listening_worker(job_ctx: Any, migrated_db_url: str) -> None:
    wake = {"voice": asyncio.Event(), "analysis": asyncio.Event()}
    stop = asyncio.Event()
    listener = asyncio.create_task(listen_for_jobs(migrated_db_url, wake, stop))  # type: ignore[arg-type]
    try:
        await asyncio.sleep(0.5)  # let it LISTEN
        async with job_ctx.sessionmaker() as db:
            await enqueue(
                db, kind="analyze_reply", lane="analysis", dedupe_key="wake-test", payload={}, max_attempts=1
            )
            assert not wake["analysis"].is_set()  # nothing before commit
            await db.commit()
        await asyncio.wait_for(wake["analysis"].wait(), 3)
        assert not wake["voice"].is_set()
    finally:
        stop.set()
        await asyncio.wait_for(listener, 5)
