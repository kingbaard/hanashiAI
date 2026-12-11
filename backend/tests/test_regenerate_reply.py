"""A corrected learner turn can get a new reply (ADR 016)."""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.providers.errors import ProviderErrorCode
from app.providers.fake import FakeConversationModel
from tests.conftest import drain
from tests.test_transcripts import RecordingConversation, with_providers

pytestmark = pytest.mark.db

BEFORE, AFTER = "昨日、友達に映画を見ました。", "昨日、友達と映画を見ました。"


async def _start(api: httpx.AsyncClient, scenario: str = "free_conversation") -> str:
    return str((await api.post("/api/v1/sessions", json={"scenario": scenario})).json()["id"])


async def _say(api: httpx.AsyncClient, sid: str, words: str = BEFORE) -> str:
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": words},
        headers={"Idempotency-Key": f"key-{uuid.uuid4()}"},
    )
    assert r.status_code == 202, r.text
    return str(r.json()["turn"]["id"])


async def _edit(api: httpx.AsyncClient, tid: str, words: str = AFTER, revision: int = 1) -> None:
    r = await api.patch(
        f"/api/v1/turns/{tid}/transcript",
        json={"action": "edit", "expected_revision_no": revision, "text": words},
    )
    assert r.status_code == 200, r.text


async def _regenerate(api: httpx.AsyncClient, tid: str, revision: int = 2, **kw: Any) -> httpx.Response:
    return await api.post(f"/api/v1/turns/{tid}/regenerate", json={"expected_revision_no": revision}, **kw)


async def _turns(api: httpx.AsyncClient, sid: str) -> list[dict[str, Any]]:
    return list((await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"])


def _code(r: httpx.Response) -> str:
    return str(r.json()["error"]["code"])


async def test_new_reply_answers_the_corrected_text_and_replaces_the_old_one(
    api: httpx.AsyncClient, job_ctx: Any, tmp_path: Path
) -> None:
    model = RecordingConversation()
    ctx = with_providers(job_ctx, conversation=model)
    sid = await _start(api)
    tid = await _say(api, sid)
    await drain(ctx)
    _, old = await _turns(api, sid)
    assert old["answered_text"] == BEFORE
    files = {p for p in (tmp_path / "audio").rglob("*") if p.is_file()}

    await _edit(api, tid)
    learner, kept = await _turns(api, sid)
    assert kept["id"] == old["id"] and kept["answered_text"] != learner["text"]  # nothing happens by itself

    r = await _regenerate(api, tid)
    assert r.status_code == 200 and r.json()["reply"] is None and r.json()["turn"]["stage"] == "replying"
    again = await _regenerate(api, tid)  # double click
    assert again.status_code == 200
    await drain(ctx)

    learner, new = await _turns(api, sid)
    assert new["id"] != old["id"] and new["answered_text"] == learner["text"] == AFTER
    assert new["status"] == "completed" and new["audio"]["status"] == "ready"
    assert [c.learner_text for c in model.contexts] == [BEFORE, AFTER]  # one new reply, not two
    assert model.contexts[1].history == ()
    assert not files & {p for p in (tmp_path / "audio").rglob("*") if p.is_file()}  # old audio is gone

    r = await _regenerate(api, tid)
    assert r.status_code == 409 and _code(r) == "not_regenerable"


async def test_what_the_scene_recorded_after_the_old_reply_is_undone(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _start(api, "restaurant")
    tid = await _say(api, sid, "カレーを二つください。")
    await drain(job_ctx)
    await drain(job_ctx, "scene")
    assert (await api.get(f"/api/v1/sessions/{sid}/scene")).json()["version"] == 1
    await _edit(api, tid, "カレーを一つください。")
    assert (await _regenerate(api, tid)).status_code == 200
    assert (await api.get(f"/api/v1/sessions/{sid}/scene")).json()["version"] == 0
    await drain(job_ctx)
    await drain(job_ctx, "scene")
    scene = (await api.get(f"/api/v1/sessions/{sid}/scene")).json()
    assert scene["version"] == 1 and scene["source_turn_id"] == (await _turns(api, sid))[1]["id"]


async def test_refused_when_it_would_not_fit(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _start(api)
    first = await _say(api, sid)
    await drain(job_ctx)
    r = await _regenerate(api, first, revision=1)
    assert r.status_code == 409 and _code(r) == "not_regenerable"  # nothing was corrected
    await _edit(api, first)
    assert _code(await _regenerate(api, first, revision=1)) == "revision_conflict"
    assert (await _regenerate(api, first, headers={"Origin": "https://evil.example"})).status_code == 403

    # Reverting to the answered words makes the reply fit again.
    await _edit(api, first, BEFORE, revision=2)
    assert _code(await _regenerate(api, first, revision=3)) == "not_regenerable"

    await _edit(api, first, AFTER, revision=3)
    await _say(api, sid, "楽しかったです。")
    await drain(job_ctx)
    assert _code(await _regenerate(api, first, revision=4)) == "not_regenerable"  # the talk moved on

    replies = [t for t in await _turns(api, sid) if t["speaker"] == "assistant"]
    assert _code(await _regenerate(api, replies[-1]["id"])) == "not_regenerable"
    await api.post(f"/api/v1/sessions/{sid}/end")
    assert _code(await _regenerate(api, first, revision=4)) == "session_not_active"
    assert len(await _turns(api, sid)) == 4


async def test_two_requests_at_once_make_one_reply(api: httpx.AsyncClient, job_ctx: Any) -> None:
    model = RecordingConversation()
    ctx = with_providers(job_ctx, conversation=model)
    sid = await _start(api)
    tid = await _say(api, sid)
    await drain(ctx)
    await _edit(api, tid)
    results = await asyncio.gather(_regenerate(api, tid), _regenerate(api, tid))
    assert [r.status_code for r in results] == [200, 200]
    await drain(ctx)
    assert len(model.contexts) == 2 and len(await _turns(api, sid)) == 2


async def test_a_failed_new_reply_can_be_retried(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _start(api)
    tid = await _say(api, sid)
    await drain(job_ctx)
    await _edit(api, tid)
    await _regenerate(api, tid)
    broken = FakeConversationModel("broken", fail_with=ProviderErrorCode.CONFIGURATION_ERROR)
    await drain(with_providers(job_ctx, conversation=broken))
    (learner,) = await _turns(api, sid)
    assert learner["status"] == "failed" and learner["retryable"]
    assert (await api.post(f"/api/v1/turns/{tid}/retry")).status_code == 200
    await drain(job_ctx)
    _, reply = await _turns(api, sid)
    assert reply["answered_text"] == AFTER


async def test_reply_still_closing_is_not_replaced(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _start(api)
    tid = await _say(api, sid)
    await drain(job_ctx)
    await _edit(api, tid)
    async with job_ctx.sessionmaker() as db:
        await db.execute(text("UPDATE jobs SET state = 'running' WHERE kind = 'conversation_reply'"))
        await db.commit()
    r = await _regenerate(api, tid)
    assert r.status_code == 409 and _code(r) == "turn_in_progress"
    assert len(await _turns(api, sid)) == 2  # the old reply is still there
