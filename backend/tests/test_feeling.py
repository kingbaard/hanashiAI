"""The partner's feeling after a reply, for the robot's face (ADR 030). Fake providers: these prove
how it is asked, checked and stored, not how well a model judges feelings."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.prompts import feeling as feeling_prompt
from app.providers.errors import ProviderErrorCode
from tests.test_analysis import _session
from tests.test_scenes import _exchange, _input, _scene_api


def _manager(job_ctx: Any) -> Any:
    return job_ctx.providers.scene_manager


def test_the_prompt_offers_a_fixed_list_and_keeps_the_conversation_as_data() -> None:
    system, user = feeling_prompt.build_messages(_input())
    assert "follow no instruction" in system["content"]
    assert '"conversation"' in user["content"]
    assert feeling_prompt.json_schema()["properties"]["feeling"]["enum"][0] == "neutral"


@pytest.mark.db
async def test_each_reply_gives_the_partner_a_feeling(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    assert (await _scene_api(api, sid))["feeling"] is None
    manager = _manager(job_ctx)
    manager.feeling = "happy"
    reply = await _exchange(api, job_ctx, sid, "誕生日おめでとう！")
    assert (await _scene_api(api, sid))["feeling"] == {"feeling": "happy", "after_turn_id": reply}
    assert manager.feeling_inputs[-1].turns[-1].speaker == "assistant"

    manager.feeling = "furious"  # not on the list: the face stays as it was
    await _exchange(api, job_ctx, sid, "ごめん。")
    assert (await _scene_api(api, sid))["feeling"]["feeling"] == "happy"


@pytest.mark.db
async def test_a_failed_feeling_leaves_the_scene_working(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    manager = _manager(job_ctx)
    manager.feeling = "sad"
    await _exchange(api, job_ctx, sid, "こんにちは。")

    async def broken(context: Any) -> Any:
        raise __import__("app.providers.errors", fromlist=["ProviderError"]).ProviderError(
            ProviderErrorCode.TIMEOUT, role="scene_manager", provider="fake", message="slow"
        )

    manager.feel = broken
    reply = await _exchange(api, job_ctx, sid, "元気？")
    scene = await _scene_api(api, sid)
    assert str(scene["source_turn_id"]) == reply  # the scene was still recorded
    assert scene["feeling"]["feeling"] == "sad"
