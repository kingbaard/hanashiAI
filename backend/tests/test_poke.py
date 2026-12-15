"""The learner's /poke (ADR 037): the partner does something that suits the moment, shown as their
action, then may speak. Fake scene manager and partner: this proves the wiring and the checks, not
what the model chooses."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.domain.scenes import SceneState, ToolCall
from app.prompts import conversation as partner_prompt
from app.prompts import scene_manager as scene_prompt
from app.providers.types import ConversationContext
from tests.conftest import drain
from tests.test_analysis import _session
from tests.test_commands import _providers
from tests.test_scenes import _exchange, _input

POUR = ToolCall("act", {"text": "お茶を入れます。", "en": "Pours some tea."})


def test_a_poke_must_act_and_says_to_follow_through() -> None:
    ctx = _input(SceneState()).model_copy(update={"action": True, "poked": True})
    system = scene_prompt.build_messages(ctx)[0]["content"]
    assert "pressed a button" in system and "said they would do something" in system
    plain = scene_prompt.build_messages(ctx.model_copy(update={"poked": False}))[0]["content"]
    assert "nudged" not in plain and "show them doing it" in plain  # what they say they do now


def test_the_partner_is_told_it_was_their_own_doing() -> None:
    context = ConversationContext(
        scenario="free_conversation",
        target_register="casual",
        skill_level="beginner",
        history=(),
        learner_text="",
        learner_text_source="confirmed",
        reacting=True,
        poked=True,
    )
    assert "of your own accord" in partner_prompt.build_messages(context)[-1]["content"]
    assert (
        "something the learner did"
        in partner_prompt.build_messages(context.model_copy(update={"poked": False}))[-1]["content"]
    )


@pytest.mark.db
async def test_a_poke_shows_the_partners_action_and_lets_them_speak(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _session(api)
    url = f"/api/v1/sessions/{sid}/scene/poke"
    r = await api.post(url)
    assert r.status_code == 409 and r.json()["error"]["code"] == "nothing_to_direct"

    reply = await _exchange(api, job_ctx, sid, "こんにちは。")
    providers = _providers(api)
    manager, partner = providers.scene_manager, providers.conversation
    manager.action, partner.reaction = POUR, "はい、どうぞ。熱いよ。"
    try:
        r = await api.post(url)
    finally:
        manager.action, partner.reaction = None, "（待つ）"
    assert r.status_code == 200, r.text
    asked = manager.action_inputs[-1]
    assert asked.poked and [t["function"]["name"] for t in asked.tools] == ["act"] and asked.chance
    [line] = [n for n in r.json()["scene"]["narrations"] if n["kind"] == "character"]
    assert line["text"].endswith("がお茶を入れます。") and line["after_turn_id"] == reply  # named
    assert partner.inputs[-1].poked and partner.inputs[-1].history[-1].by_partner
    said = r.json()["reaction_turn_id"]
    events = (await api.get(f"/api/v1/turns/{said}/events")).json()
    assert events["turn"]["text"] == "はい、どうぞ。熱いよ。"
    await drain(job_ctx, "voice")

    # Poked again before anyone speaks: another action after the same reply (the reaction).
    manager.action = ToolCall("act", {"text": "お菓子を出します。", "en": "Brings out some snacks."})
    try:
        r = await api.post(url)
    finally:
        manager.action = None
    assert r.status_code == 200, r.text
    assert [n["text"][-9:] for n in r.json()["scene"]["narrations"] if n["kind"] == "character"][
        -1
    ] == "お菓子を出します。"


@pytest.mark.db
async def test_nothing_to_do_is_refused_and_nothing_is_shown(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    await _exchange(api, job_ctx, sid, "こんにちは。")
    manager = _providers(api).scene_manager
    manager.action = ToolCall("act", {"text": "「はい」と言います。"})  # speech is not an action
    try:
        r = await api.post(f"/api/v1/sessions/{sid}/scene/poke")
    finally:
        manager.action = None
    assert r.status_code == 409 and r.json()["error"]["code"] == "cannot_direct"
    assert "cannot be shown" in (manager.action_inputs[-1].refused or "")  # asked once more first
    scene = (await api.get(f"/api/v1/sessions/{sid}/scene")).json()
    assert not [n for n in scene["narrations"] if n["kind"] == "character"]


@pytest.mark.db
async def test_a_poke_needs_an_allowed_origin(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    r = await api.post(f"/api/v1/sessions/{sid}/scene/poke", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
