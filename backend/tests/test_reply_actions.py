"""The learner can delete the partner's latest reply, or ask for another one (ADR 043)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select, text

from app.db.models import MemoryItem
from app.providers.embeddings import FakeEmbeddingModel
from app.providers.types import ConversationContext, ConversationReply
from tests.conftest import drain
from tests.test_regenerate_reply import BEFORE, _code, _say, _start, _turns
from tests.test_transcripts import RecordingConversation, with_providers

pytestmark = pytest.mark.db


class Numbered(RecordingConversation):
    """Each reply is different, so a new reply can be told from the old one."""

    async def generate(self, context: ConversationContext) -> ConversationReply:
        reply = await super().generate(context)
        return reply.model_copy(update={"text": f"{len(self.contexts)}回目の返事です。"})


async def _again(api: httpx.AsyncClient, tid: str, reply_id: str, revision: int = 1) -> httpx.Response:
    return await api.post(
        f"/api/v1/turns/{tid}/regenerate", json={"expected_revision_no": revision, "reply_id": reply_id}
    )


async def _delete(api: httpx.AsyncClient, tid: str, reply_id: str, **kw: Any) -> httpx.Response:
    return await api.delete(f"/api/v1/turns/{tid}/reply", params={"reply_id": reply_id}, **kw)


async def _memory(ctx: Any, tid: str) -> dict[str, str]:
    async with ctx.sessionmaker() as db:
        rows = await db.scalars(select(MemoryItem).where(MemoryItem.turn_id == uuid.UUID(tid)))
        return {m.kind: m.text for m in rows}


def _ctx(job_ctx: Any) -> tuple[Any, Numbered]:
    model = Numbered()
    return with_providers(job_ctx, conversation=model, embedding=FakeEmbeddingModel()), model


async def _settle(ctx: Any) -> None:
    await drain(ctx, "voice")
    await drain(ctx, "analysis")  # feedback and memory
    await drain(ctx, "scene")


async def test_another_reply_to_the_same_words(api: httpx.AsyncClient, job_ctx: Any, tmp_path: Path) -> None:
    ctx, model = _ctx(job_ctx)
    sid = await _start(api)
    tid = await _say(api, sid)
    await _settle(ctx)
    _, old = await _turns(api, sid)
    assert old["text"] == "1回目の返事です。"
    assert "1回目" in (await _memory(ctx, tid))["exchange"]
    files = {p for p in (tmp_path / "audio").rglob("*") if p.is_file()}

    r = await _again(api, tid, old["id"])
    assert r.status_code == 200 and r.json()["reply"] is None
    assert "exchange" not in await _memory(ctx, tid)  # the old reply is not recalled meanwhile
    assert (await _again(api, tid, old["id"])).status_code == 200  # double click: still one
    await _settle(ctx)

    learner, new = await _turns(api, sid)
    assert new["id"] != old["id"] and new["text"] == "2回目の返事です。"
    assert learner["text"] == BEFORE and len(model.contexts) == 2
    assert not files & {p for p in (tmp_path / "audio").rglob("*") if p.is_file()}
    assert "2回目" in (await _memory(ctx, tid))["exchange"]  # memory quotes the new reply

    # A retry of the first request, after the new reply is done, changes nothing.
    assert (await _again(api, tid, old["id"])).status_code == 200
    await _settle(ctx)
    assert [t["id"] for t in await _turns(api, sid)] == [learner["id"], new["id"]]


async def test_deleting_a_reply_leaves_the_turn_unanswered(
    api: httpx.AsyncClient, job_ctx: Any, tmp_path: Path
) -> None:
    ctx, model = _ctx(job_ctx)
    sid = await _start(api, "restaurant")
    tid = await _say(api, sid, "カレーを二つください。")
    await _settle(ctx)
    assert (await api.get(f"/api/v1/sessions/{sid}/scene")).json()["version"] == 1
    _, reply = await _turns(api, sid)
    files = {p for p in (tmp_path / "audio").rglob("*") if p.is_file()}  # the reply's (text turn)
    assert files

    r = await _delete(api, tid, reply["id"])
    assert r.status_code == 200, r.text
    assert r.json()["reply"] is None and r.json()["done"] and r.json()["turn"]["status"] == "completed"
    assert (await api.get(f"/api/v1/sessions/{sid}/scene")).json()["version"] == 0  # the order is undone
    assert not files & {p for p in (tmp_path / "audio").rglob("*") if p.is_file()}
    assert (await _delete(api, tid, reply["id"])).status_code == 200  # repeated: nothing more

    await drain(ctx, "analysis")  # memory: the learner's line alone, no reply quoted
    assert (await _memory(ctx, tid))["exchange"] == "Learner: カレーを二つください。"

    # The conversation goes on: the next line is answered, with the earlier line unanswered.
    await _say(api, sid, "やっぱり一つでお願いします。")
    await _settle(ctx)
    speakers = [t["speaker"] for t in await _turns(api, sid)]
    assert speakers == ["learner", "learner", "assistant"]
    assert [t.speaker for t in model.contexts[-1].history] == ["learner"]


async def test_only_the_latest_finished_reply_of_an_active_session(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _start(api)
    first = await _say(api, sid)
    await drain(job_ctx)
    _, first_reply = await _turns(api, sid)
    assert (
        await _delete(api, first, first_reply["id"], headers={"Origin": "https://evil.example"})
    ).status_code == 403

    second = await _say(api, sid, "楽しかったです。")
    # Still answering the second turn.
    assert _code(await _delete(api, second, str(uuid.uuid4()))) == "turn_in_progress"
    await drain(job_ctx)
    for r in (await _delete(api, first, first_reply["id"]), await _again(api, first, first_reply["id"])):
        assert r.status_code == 409 and _code(r) == "not_regenerable"  # the talk moved on
    second_reply = (await _turns(api, sid))[-1]
    assert _code(await _delete(api, second_reply["id"], second_reply["id"])) == "not_regenerable"

    async with job_ctx.sessionmaker() as db:  # the reply's job is still closing, just after the audio
        await db.execute(text("UPDATE jobs SET state = 'running' WHERE kind = 'conversation_reply'"))
        await db.commit()
    assert _code(await _again(api, second, second_reply["id"])) == "turn_in_progress"

    await api.post(f"/api/v1/sessions/{sid}/end")
    assert _code(await _delete(api, second, second_reply["id"])) == "session_not_active"
    assert len(await _turns(api, sid)) == 4
    other = str(uuid.uuid4())
    assert (await _delete(api, other, other)).status_code == 404


# --- Going on from an earlier turn (ADR 044) ---------------------------------------------------


async def _from_here(api: httpx.AsyncClient, tid: str, revision: int, reply_id: str | None) -> httpx.Response:
    body: dict[str, Any] = {"expected_revision_no": revision, "discard_later": True}
    if reply_id:
        body["reply_id"] = reply_id
    return await api.post(f"/api/v1/turns/{tid}/regenerate", json=body)


async def test_an_earlier_turn_can_be_edited_and_the_talk_goes_on_from_there(
    api: httpx.AsyncClient, job_ctx: Any, tmp_path: Path
) -> None:
    ctx, model = _ctx(job_ctx)
    sid = await _start(api, "restaurant")
    first = await _say(api, sid, "カレーを二つください。")
    await _settle(ctx)
    second = await _say(api, sid, "それと、お水もお願いします。")
    await _settle(ctx)
    third = await _say(api, sid, "お会計をお願いします。")
    await _settle(ctx)
    turns = await _turns(api, sid)
    assert len(turns) == 6
    scene_before = (await api.get(f"/api/v1/sessions/{sid}/scene")).json()["version"]
    assert scene_before >= 1
    files = {p for p in (tmp_path / "audio").rglob("*") if p.is_file()}
    assert (await _memory(ctx, second)) and (await _memory(ctx, third))

    # Without the flag an earlier turn is refused, as before (ADR 016).
    assert _code(await _again(api, first, turns[1]["id"])) == "not_regenerable"

    edited = await api.patch(
        f"/api/v1/turns/{first}/transcript",
        json={"action": "edit", "expected_revision_no": 1, "text": "カレーを一つください。"},
    )
    assert edited.status_code == 200, edited.text
    r = await _from_here(api, first, 2, turns[1]["id"])
    assert r.status_code == 200, r.text
    assert r.json()["reply"] is None and r.json()["turn"]["stage"] == "replying"
    assert [t["id"] for t in await _turns(api, sid)] == [first]  # everything after it is gone
    assert (await api.get(f"/api/v1/sessions/{sid}/scene")).json()["version"] == 0
    assert not await _memory(ctx, second) and not await _memory(ctx, third)
    assert not files & {p for p in (tmp_path / "audio").rglob("*") if p.is_file()}
    assert (await _from_here(api, first, 2, turns[1]["id"])).status_code == 200  # double click

    await _settle(ctx)
    learner, reply = await _turns(api, sid)
    assert learner["text"] == "カレーを一つください。" and reply["answered_text"] == learner["text"]
    assert model.contexts[-1].learner_text == "カレーを一つください。" and model.contexts[-1].history == ()
    assert "カレーを一つ" in (await _memory(ctx, first))["exchange"]
    # The talk goes on, numbered after the turns that are left.
    nxt = await _say(api, sid, "ありがとうございます。")
    await _settle(ctx)
    assert [t["sequence_no"] for t in await _turns(api, sid)] == [1, 2, 3, 4]
    assert nxt != second


async def test_going_on_from_an_earlier_turn_waits_for_the_talk_to_settle(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _start(api)
    first = await _say(api, sid)
    await drain(job_ctx)
    reply_id = (await _turns(api, sid))[1]["id"]
    await _say(api, sid, "楽しかったです。")  # still being answered
    assert _code(await _from_here(api, first, 1, reply_id)) == "turn_in_progress"
    await drain(job_ctx)
    await api.post(f"/api/v1/sessions/{sid}/end")
    assert _code(await _from_here(api, first, 1, reply_id)) == "session_not_active"
    assert len(await _turns(api, sid)) == 4


async def test_an_earlier_turn_without_a_reply_can_be_answered_again(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _start(api)
    first = await _say(api, sid)
    await drain(job_ctx)
    _, reply = await _turns(api, sid)
    assert (await _delete(api, first, reply["id"])).status_code == 200
    await _say(api, sid, "楽しかったです。")
    await drain(job_ctx)
    assert (await _from_here(api, first, 1, None)).status_code == 200
    await drain(job_ctx)
    learner, new = await _turns(api, sid)
    assert learner["id"] == first and new["in_reply_to_turn_id"] == first
