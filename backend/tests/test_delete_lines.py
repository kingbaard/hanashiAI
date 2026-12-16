"""The learner can delete a line about what the partner did or what happened, and the partner's
latest reaction to an action (ADR 045)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.db.models import SceneStateRow
from app.db.models import Turn as TurnRow
from app.domain.scenes import Narration, SceneState, Thread, ToolCall
from tests.conftest import drain
from tests.test_analysis import _session, with_providers
from tests.test_commands import _providers
from tests.test_scenes import _exchange
from tests.test_transcripts import RecordingConversation

pytestmark = pytest.mark.db


async def _seed(ctx: Any, sid: str, first: str, second: str) -> None:
    """Every scene version gets the lines said after the replies it has seen, as the job would."""
    async with ctx.sessionmaker() as db:
        rows = (
            await db.scalars(select(SceneStateRow).where(SceneStateRow.session_id == uuid.UUID(sid)))
        ).all()
        for row in rows:
            state = SceneState.model_validate(row.state)
            lines = [
                Narration(kind="character", text="遥はコーヒーを一口飲みます。", after_turn_id=first),
                Narration(kind="move", text="二人は外に出ます。", after_turn_id=first),
            ]
            threads: tuple[Thread, ...] = ()
            if row.version >= 2:
                lines.append(Narration(kind="event", text="五時の鐘が鳴ります。", after_turn_id=second))
                threads = (Thread(text="The bell keeps ringing.", after_turn_id=second),)
            row.state = state.model_copy(update={"narrations": tuple(lines), "threads": threads}).model_dump(
                mode="json"
            )
        await db.commit()


async def _versions(ctx: Any, sid: str) -> list[SceneState]:
    async with ctx.sessionmaker() as db:
        rows = await db.scalars(
            select(SceneStateRow)
            .where(SceneStateRow.session_id == uuid.UUID(sid))
            .order_by(SceneStateRow.version)
        )
        return [SceneState.model_validate(r.state) for r in rows]


async def test_a_line_is_gone_from_every_version_with_what_it_started(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _session(api)
    first = await _exchange(api, job_ctx, sid, "こんにちは。")
    second = await _exchange(api, job_ctx, sid, "今日は暑いですね。")
    await _seed(job_ctx, sid, first, second)
    url = f"/api/v1/sessions/{sid}/scene/narrations"

    r = await api.delete(url, params={"after_turn_id": second, "kind": "event"})
    assert r.status_code == 200, r.text
    assert [n["kind"] for n in r.json()["narrations"]] == ["character", "move"]
    latest = (await _versions(job_ctx, sid))[-1]
    assert latest.threads == ()  # the bell's consequence went with it
    assert (
        await api.delete(url, params={"after_turn_id": second, "kind": "event"})
    ).status_code == 200  # again

    r = await api.delete(url, params={"after_turn_id": first, "kind": "character"})
    assert [n["kind"] for n in r.json()["narrations"]] == ["move"]
    for state in await _versions(job_ctx, sid):  # no earlier version can bring them back
        assert [n.kind for n in state.narrations] == ["move"]

    # The partner is no longer told about them; the line that stays still reaches it.
    partner = RecordingConversation()
    await _exchange(api, with_providers(job_ctx, conversation=partner), sid, "そうですね。")
    told = " ".join(t.narration or "" for t in partner.contexts[-1].history)
    assert "外に出ます" in told and "コーヒー" not in told and "鐘" not in told


async def test_only_actions_and_events_from_this_learner_with_a_trusted_origin(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _session(api)
    first = await _exchange(api, job_ctx, sid, "こんにちは。")
    await _seed(job_ctx, sid, first, first)
    url = f"/api/v1/sessions/{sid}/scene/narrations"
    assert (await api.delete(url, params={"after_turn_id": first, "kind": "reply"})).status_code == 422
    assert (
        await api.delete(
            url,
            params={"after_turn_id": first, "kind": "character"},
            headers={"Origin": "https://evil.example"},
        )
    ).status_code == 403
    other = f"/api/v1/sessions/{uuid.uuid4()}/scene/narrations"
    assert (await api.delete(other, params={"after_turn_id": first, "kind": "character"})).status_code == 404
    assert [n.kind for n in (await _versions(job_ctx, sid))[-1].narrations] == ["character", "move"]


async def test_moves_and_the_outcomes_of_actions_too_one_at_a_time(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _session(api)
    first = await _exchange(api, job_ctx, sid, "こんにちは。")
    await _seed(job_ctx, sid, first, first)
    url = f"/api/v1/sessions/{sid}/scene/narrations"
    manager = _providers(api).scene_manager
    for outcome in ("コインを投げると、表が出ました。", "もう一度投げると、裏が出ました。"):
        manager.direction = ToolCall("narrate", {"text": outcome, "partner_responds": False})
        try:
            r = await api.post(f"/api/v1/sessions/{sid}/scene/act", json={"action": "I flip a coin"})
        finally:
            manager.direction = None
        assert r.status_code == 200, r.text

    def texts(scene: dict[str, Any]) -> list[str]:
        return [str(n["text"]) for n in scene["narrations"]]

    assert texts(r.json()["scene"])[-2:] == [
        "コインを投げると、表が出ました。",
        "もう一度投げると、裏が出ました。",
    ]

    # Only the chosen outcome goes, though both follow the same reply.
    r = await api.delete(
        url, params={"after_turn_id": first, "kind": "direction", "text": "コインを投げると、表が出ました。"}
    )
    assert r.status_code == 200, r.text
    assert "コインを投げると、表が出ました。" not in texts(r.json())
    assert "もう一度投げると、裏が出ました。" in texts(r.json())
    r = await api.delete(url, params={"after_turn_id": first, "kind": "move", "text": "二人は外に出ます。"})
    assert "二人は外に出ます。" not in texts(r.json()) and "遥はコーヒーを一口飲みます。" in texts(r.json())


async def test_the_latest_reaction_can_be_deleted(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    reply = await _exchange(api, job_ctx, sid, "こんにちは。")
    partner = _providers(api).conversation
    partner.reaction = "あ、裏だね！"
    try:
        r = await api.post(f"/api/v1/sessions/{sid}/scene/act", json={"action": "I flip a coin"})
    finally:
        partner.reaction = "（待つ）"
    reacted = r.json()["reaction_turn_id"]
    assert _code(await api.delete(f"/api/v1/turns/{reacted}")) == "turn_in_progress"  # audio still coming
    await drain(job_ctx, "voice")
    assert _code(await api.delete(f"/api/v1/turns/{reply}")) == "not_regenerable"  # a reply, not a reaction

    assert (await api.delete(f"/api/v1/turns/{reacted}")).status_code == 204
    items = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert reacted not in {t["id"] for t in items} and items[-1]["id"] == reply
    assert (await api.delete(f"/api/v1/turns/{reacted}")).status_code == 404  # already gone

    partner = RecordingConversation()
    await _exchange(api, with_providers(job_ctx, conversation=partner), sid, "そうですね。")
    said = [t.text for t in partner.contexts[-1].history]
    assert "こんにちは。" in said and "あ、裏だね！" not in said


def _code(r: httpx.Response) -> str:
    return str(r.json()["error"]["code"])


# --- Another reaction (ADR 046) -------------------------------------------------------------------


async def _react(api: httpx.AsyncClient, ctx: Any, sid: str, line: str) -> str:
    partner = _providers(api).conversation
    partner.reaction = line
    try:
        r = await api.post(f"/api/v1/sessions/{sid}/scene/act", json={"action": "I flip a coin"})
    finally:
        partner.reaction = "（待つ）"
    await drain(ctx, "voice")
    return str(r.json()["reaction_turn_id"])


async def test_a_reaction_can_be_made_again_the_same_way(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    reply = await _exchange(api, job_ctx, sid, "こんにちは。")
    old = await _react(api, job_ctx, sid, "あ、裏だね！")
    async with job_ctx.sessionmaker() as db:
        row = await db.get(TurnRow, uuid.UUID(old))
        assert row is not None and row.reaction_cause == "action"

    partner = _providers(api).conversation
    partner.reaction = "表だったらよかったのに！"
    try:
        r = await api.post(f"/api/v1/turns/{old}/reaction/regenerate")
    finally:
        partner.reaction = "（待つ）"
    assert r.status_code == 200, r.text
    new = r.json()["reaction_turn_id"]
    assert new and new != old and r.json()["scene"]["narrations"]  # the coin's outcome is still there
    asked = partner.inputs[-1]
    assert asked.reacting and not asked.poked and "あ、裏だね！" not in [t.text for t in asked.history]
    items = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert [t["id"] for t in items][-2:] == [reply, new] and items[-1]["text"] == "表だったらよかったのに！"
    assert (await api.post(f"/api/v1/turns/{old}/reaction/regenerate")).status_code == 404  # repeated

    # If the partner now waits (asked twice), there is no reaction, and the learner goes on.
    await drain(job_ctx, "voice")
    calls = len(partner.inputs)
    r = await api.post(f"/api/v1/turns/{new}/reaction/regenerate")
    assert r.status_code == 200 and r.json()["reaction_turn_id"] is None
    assert len(partner.inputs) == calls + 2
    assert (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"][-1]["id"] == reply


async def test_only_the_latest_finished_reaction_is_made_again(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    reply = await _exchange(api, job_ctx, sid, "こんにちは。")
    assert _code(await api.post(f"/api/v1/turns/{reply}/reaction/regenerate")) == "not_regenerable"
    reacted = await _react(api, job_ctx, sid, "あ、裏だね！")
    url = f"/api/v1/turns/{reacted}/reaction/regenerate"
    assert (await api.post(url, headers={"Origin": "https://evil.example"})).status_code == 403
    await api.post(f"/api/v1/sessions/{sid}/end")
    assert _code(await api.post(url)) == "session_not_active"
