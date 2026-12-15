"""Consequences of the learner's actions (ADR 039): what follows is kept as an open thread, the
partner may act on it at once, and a later event carries it on. Fake models: this proves the
wiring and the rules, not what Gemma chooses (see the ADR's live check)."""

from __future__ import annotations

import dataclasses
from typing import Any

import httpx
import pytest

from app.domain.scenes import SceneState, Thread, ToolCall, apply_calls
from app.prompts import conversation as partner_prompt
from app.prompts import scene_manager as scene_prompt
from app.providers.types import ConversationContext
from app.services.scenes import settle_luck
from tests.test_analysis import _session, with_providers
from tests.test_commands import _providers
from tests.test_scenes import _exchange, _input, _scene_api

REPLY = "00000000-0000-4000-8000-0000000000a1"


def test_a_line_opens_and_closes_threads() -> None:
    call = ToolCall("narrate", {"text": "お金を取って逃げます。", "follows": "The owner calls the police."})
    state, [ok] = apply_calls(SceneState(), (call,), reply_turn_id=REPLY, narration="direction")
    assert ok.ok and state.threads == (Thread(text="The owner calls the police.", after_turn_id=REPLY),)
    arrive = ToolCall(
        "narrate",
        {
            "text": "警察官が来ました。",
            "continues": 1,
            "follows": "The officers want to talk to the learner.",
        },
    )
    state, _ = apply_calls(state, (arrive,), reply_turn_id="r2", narration="event")
    assert [t.text for t in state.threads] == ["The officers want to talk to the learner."]
    bad = ToolCall("narrate", {"text": "雨が降ってきました。", "continues": "x"})
    later, [applied] = apply_calls(state, (bad,), reply_turn_id="r3", narration="event")
    assert applied.ok and later.threads == state.threads  # a bad number is ignored, not refused
    many = SceneState(threads=tuple(Thread(text=f"t{n}", after_turn_id=REPLY) for n in range(3)))
    more = ToolCall("narrate", {"text": "ドアが開きます。", "follows": "t3"})
    assert [t.text for t in apply_calls(many, (more,), reply_turn_id="r4", narration="event")[0].threads] == [
        "t1",
        "t2",
        "t3",
    ]


def test_what_follows_matches_the_outcome() -> None:
    line = ToolCall(
        "narrate",
        {
            "text": "盗みました。",
            "en": "You get it.",
            "odds": 20,
            "text_if_fails": "見つかりました。",
            "en_if_fails": "You are seen.",
            "follows": "Nobody notices yet.",
            "follows_if_fails": "The owner calls the police.",
        },
    )
    draw: dict[str, str | int] = {"coin": "表 (heads)", "die": 1, "die2": 1, "percent": 90}
    [caught], _ = settle_luck((line,), draw)
    assert caught.arguments["follows"] == "The owner calls the police."
    [got], _ = settle_luck((line,), draw | {"percent": 5})
    assert got.arguments["follows"] == "Nobody notices yet."


def test_the_models_are_told_what_is_still_to_come() -> None:
    open_ = SceneState(threads=(Thread(text="The owner called the police.", after_turn_id=REPLY),))
    event = _input(open_).model_copy(update={"narration": True})
    [system, user] = scene_prompt.build_messages(event)
    assert "open_threads" in system["content"] and "1. The owner called the police." in user["content"]
    respond = _input(open_).model_copy(update={"action": True, "responding": True})
    assert "in proportion" in scene_prompt.build_messages(respond)[0]["content"]
    context = ConversationContext(
        scenario="free_conversation",
        target_register="casual",
        skill_level="beginner",
        learner_text="",
        learner_text_source="confirmed",
        reacting=True,
        responded=True,
        learner_did="コップを壁に投げます。",
        partner_did="Calls the manager.",
        scene=open_,
    )
    messages = partner_prompt.build_messages(context)
    assert "The owner called the police." in messages[0]["content"]
    assert "The learner, not you, just did this: コップを壁に投げます。" in messages[-1]["content"]


@pytest.mark.db
async def test_the_partner_acts_on_it_and_the_police_come_later(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    await _exchange(api, job_ctx, sid, "こんにちは。")
    providers = _providers(api)
    manager, partner = providers.scene_manager, providers.conversation
    grab = {
        "text": "レジからお金を取ります。",
        "en": "You grab money from the till.",
        "follows": "The staff will call the police.",
        "partner_responds": True,
    }
    manager.direction = ToolCall("narrate", grab)
    manager.action = ToolCall(
        "act", {"text": "警察に電話します。", "en": "Calls the police.", "follows": "Officers will come."}
    )
    partner.reaction = "警察を呼びましたよ！"
    try:
        r = await api.post(f"/api/v1/sessions/{sid}/scene/act", json={"action": "I grab the money"})
        assert r.status_code == 200, r.text
        assert manager.action_inputs[-1].responding and not manager.action_inputs[-1].poked
        lines = [(n["kind"], n["text"][-9:]) for n in r.json()["scene"]["narrations"]][-2:]
        assert lines == [("direction", "レジからお金を取ります。"[-9:]), ("character", "警察に電話します。")]
        asked = partner.inputs[-1]
        assert asked.responded and asked.learner_did == "レジからお金を取ります。"
        assert r.json()["reaction_turn_id"]
    finally:
        manager.direction, manager.action, partner.reaction = None, None, "（待つ）"

    # Both threads stay open until an event carries them on, which is due soon.
    manager.narration = ToolCall("narrate", {"text": "警察官が店に入ってきます。", "continues": 1})
    ctx = with_providers(job_ctx, scene_manager=manager)  # the job and the API share one fake
    ctx = dataclasses.replace(ctx, settings=ctx.settings.model_copy(update={"scene_action_min_replies": 0}))
    try:
        for n in range(2):
            await _exchange(api, ctx, sid, f"すみません{n}。")
    finally:
        manager.narration = None
    scene = await _scene_api(api, sid)
    events = [n["text"] for n in scene["narrations"] if n["kind"] == "event"]
    assert "警察官が店に入ってきます。" in events
    assert any(i.state.threads for i in manager.narration_inputs)  # told what is still to come


@pytest.mark.db
async def test_nothing_follows_when_nobody_noticed(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    await _exchange(api, job_ctx, sid, "こんにちは。")
    manager = _providers(api).scene_manager
    manager.direction = ToolCall("narrate", {"text": "財布を盗めませんでした。", "partner_responds": False})
    try:
        asked = len(manager.action_inputs)
        r = await api.post(f"/api/v1/sessions/{sid}/scene/act", json={"action": "I pickpocket him"})
    finally:
        manager.direction = None
    assert r.status_code == 200 and len(manager.action_inputs) == asked  # no response asked for
