"""Bolder partner actions, and sexual ones only where adult talk is allowed (ADR 047)."""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import update

from app.db.models import ConversationSession
from app.domain.scenes import SceneState, ToolCall
from app.prompts import scene_manager as scene_prompt
from tests.conftest import TEST_TOUCH_WORDING, TRUSTED_ORIGIN
from tests.test_analysis import _session, with_providers
from tests.test_commands import _providers
from tests.test_scenes import _exchange, _input


@pytest.fixture
async def adult_api(client_factory: Any, migrated_db_url: str) -> Any:
    """The API of a deployment with ``ADULT_CONTENT`` on (ADR 047)."""
    async with client_factory(database_url=migrated_db_url, adult_content=True) as client:
        client.headers["Origin"] = TRUSTED_ORIGIN
        yield client


def test_every_action_prompt_allows_touch_and_only_the_adult_one_more() -> None:
    base = _input(SceneState()).model_copy(update={"action": True})
    for kind in ({}, {"poked": True}, {"responding": True}):
        plain = scene_prompt.build_messages(base.model_copy(update=kind))[0]["content"]
        adult = scene_prompt.build_messages(base.model_copy(update={**kind, "adult": True}))[0]["content"]
        assert scene_prompt.TOUCH in plain and "nothing sexual" in plain and TEST_TOUCH_WORDING not in plain
        assert TEST_TOUCH_WORDING in adult and scene_prompt.TOUCH not in adult
        assert "{touch}" not in plain + adult
    # The learner's own /do and the events are untouched: nothing about touching the learner.
    for other in ({"direction": "x", "acting": True}, {"narration": True}):
        system = scene_prompt.build_messages(base.model_copy(update={**other, "action": False}))[0]
        assert TEST_TOUCH_WORDING not in system["content"] and scene_prompt.TOUCH not in system["content"]


async def _style(job_ctx: Any, sid: str, style: str) -> None:
    async with job_ctx.sessionmaker() as db:  # as if chosen when the session started
        await db.execute(
            update(ConversationSession)
            .where(ConversationSession.id == uuid.UUID(sid))
            .values(speaking_style=style)
        )
        await db.commit()


async def _poke(api: httpx.AsyncClient, sid: str) -> bool:
    manager = _providers(api).scene_manager
    lines = ("肩にもたれます。", "手を取ります。", "身を寄せます。", "腕に触れます。", "顔を近づけます。")
    manager.action = ToolCall("act", {"text": lines[len(manager.action_inputs) % len(lines)]})
    try:
        r = await api.post(f"/api/v1/sessions/{sid}/scene/poke")
    finally:
        manager.action = None
    assert r.status_code == 200, r.text
    return bool(manager.action_inputs[-1].adult)


async def test_adult_actions_only_for_close_friends_with_no_sign_of_a_minor(
    adult_api: httpx.AsyncClient, job_ctx: Any
) -> None:
    api = adult_api
    sid = await _session(api)
    await _exchange(api, job_ctx, sid, "こんにちは。")
    assert not await _poke(api, sid)  # the standard style: touch, nothing sexual
    await _style(job_ctx, sid, "close_friend")
    assert await _poke(api, sid)
    # Once anything suggests someone is under 18, it stays off for the rest of the session.
    await _exchange(api, job_ctx, sid, "実は私、高校生なんだ。")
    assert not await _poke(api, sid)
    await _exchange(api, job_ctx, sid, "うそ、大人だよ。")
    assert not await _poke(api, sid)


async def _reply_actions(
    api: httpx.AsyncClient, job_ctx: Any, sid: str, *, adult_content: bool = True
) -> list[bool]:
    """Whether ``adult`` was set on the partner's own actions after replies (the scene job)."""
    manager = _providers(api).scene_manager
    ctx = with_providers(job_ctx, scene_manager=manager)  # the job and the API share one fake
    ctx = dataclasses.replace(
        ctx,
        settings=ctx.settings.model_copy(
            update={
                "scene_action_min_replies": 1,
                "scene_narration_min_replies": 0,
                "adult_content": adult_content,
            }
        ),
    )
    before = len(manager.action_inputs)
    for n in range(8):  # until the scene job asks for an action of the partner's own
        await _exchange(api, ctx, sid, f"そうだね、{n}回目。")
        if len(manager.action_inputs) > before:
            break
    asked = [i.adult for i in manager.action_inputs[before:] if not i.poked]
    assert asked
    return asked


async def test_the_action_after_each_reply_follows_the_same_rule(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    plain = await _session(api)
    assert not any(await _reply_actions(api, job_ctx, plain))
    friend = await _session(api)
    await _style(job_ctx, friend, "close_friend")
    assert all(await _reply_actions(api, job_ctx, friend))
    other = await _session(api)
    await _style(job_ctx, other, "close_friend")
    assert not any(await _reply_actions(api, job_ctx, other, adult_content=False))


async def test_with_adult_content_off_not_even_a_close_friend(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """The default deployment (``ADULT_CONTENT`` off), as the grader stack runs it."""
    sid = await _session(api)
    await _exchange(api, job_ctx, sid, "こんにちは。")
    await _style(job_ctx, sid, "close_friend")
    assert not await _poke(api, sid)
    assert not _providers(api).conversation.inputs[-1].adult_content
