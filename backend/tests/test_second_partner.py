"""A second partner the learner describes and names (ADR 048), building on group scenes (ADR 027)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from app.domain.personas import companion_for, persona_for
from app.domain.setup import SessionSetup
from app.prompts.conversation import system_prompt
from app.providers.types import ConversationContext
from tests.conftest import TEST_CLOSE_FRIEND_WORDING

SID = uuid.UUID("12345678-1234-4234-8234-123456789abc")


def _prompt(setup: SessionSetup, *, style: str = "standard") -> str:
    partner = persona_for("free_conversation", SID, setup)
    return system_prompt(
        ConversationContext(
            scenario="free_conversation",
            target_register="casual",
            skill_level="beginner",
            learner_text="やあ",
            learner_text_source="confirmed",
            setup=setup,
            persona=partner,
            companion=companion_for(SID, partner, setup) if setup.with_friend else None,
            speaking_style=style,
            adult_content=True,
        )
    )


def test_a_described_friend_joins_with_their_own_name_and_description() -> None:
    assert not SessionSetup().with_friend
    assert SessionSetup(group=True).with_friend
    assert SessionSetup(friend="My older sister.").with_friend  # describing them is enough
    setup = SessionSetup(friend="My older sister. Bossy.", friend_name="花子")
    partner = persona_for("free_conversation", SID, setup)
    friend = companion_for(SID, partner, setup)
    assert (friend.name, friend.reading, friend.about) == ("花子", "", "My older sister. Bossy.")
    prompt = _prompt(setup)
    assert '"My older sister. Bossy."' in prompt and "Never write 花子's lines" in prompt
    assert "How they know you and the learner is as described" in prompt


def test_a_described_friend_without_a_name_never_shares_the_partners() -> None:
    for n in range(40):
        sid = uuid.UUID(int=n * 7919 + 1)
        setup = SessionSetup(friend="Someone loud.", partner="Someone quiet.")
        partner = persona_for("free_conversation", sid, setup)
        assert companion_for(sid, partner, setup).name != partner.name


def test_without_a_description_the_friend_comes_from_the_pool_as_before() -> None:
    partner = persona_for("free_conversation", SID)
    assert companion_for(SID, partner) == companion_for(SID, partner, SessionSetup(group=True))


def test_a_minor_in_the_friends_description_turns_on_the_age_rule() -> None:
    adult = _prompt(SessionSetup(friend="My coworker."), style="close_friend")
    young = _prompt(
        SessionSetup(friend="My little brother, a high school student (16)."), style="close_friend"
    )
    assert "out of the question" in young and TEST_CLOSE_FRIEND_WORDING not in young
    assert TEST_CLOSE_FRIEND_WORDING in adult


@pytest.mark.db
async def test_the_scene_shows_the_second_partner(api: httpx.AsyncClient) -> None:
    body = {"scenario": "free_conversation", "setup": {"friend": "My older sister.", "friend_name": "花子"}}
    sid = (await api.post("/api/v1/sessions", json=body)).json()["id"]
    scene = (await api.get(f"/api/v1/sessions/{sid}/scene")).json()
    assert scene["companion"] == {
        "relationship": "friend",
        "name": "花子",
        "reading": None,
        "about": "My older sister.",
    }
    alone = (await api.post("/api/v1/sessions", json={"scenario": "free_conversation"})).json()["id"]
    assert (await api.get(f"/api/v1/sessions/{alone}/scene")).json()["companion"] is None
    too_long = {"scenario": "free_conversation", "setup": {"friend": "x" * 1001}}
    assert (await api.post("/api/v1/sessions", json=too_long)).status_code == 422


# --- Either partner acts (ADR 048) --------------------------------------------------------------


def test_act_says_who_and_the_line_names_them() -> None:
    from app.domain.scenes import SceneState, ToolCall, action_tools, apply_calls

    [act, _] = action_tools(second=True)
    params = act["function"]["parameters"]
    assert params["properties"]["who"]["enum"] == ["partner", "second"] and "who" in params["required"]
    assert "who" not in action_tools()[0]["function"]["parameters"]["properties"]  # one partner
    call = ToolCall("act", {"who": "second", "text": "腕を組みます。", "en": "Folds her arms."})
    _, [applied] = apply_calls(
        SceneState(), (call,), reply_turn_id="r", narration="character", actor="健太", second_actor="花子"
    )
    assert applied.ok
    new, _ = apply_calls(
        SceneState(), (call,), reply_turn_id="r", narration="character", actor="健太", second_actor="花子"
    )
    assert new.narrations[-1].text == "花子が腕を組みます。"
    partner = ToolCall("act", {"who": "partner", "text": "笑います。", "en": "Laughs."})
    new, _ = apply_calls(
        SceneState(), (partner,), reply_turn_id="r", narration="character", actor="健太", second_actor="花子"
    )
    assert new.narrations[-1].text == "健太が笑います。"


def test_the_scene_manager_is_told_about_both() -> None:
    from app.domain.scenes import SceneState
    from app.prompts import scene_manager as scene_prompt
    from tests.test_scenes import _input

    base = _input(SceneState()).model_copy(
        update={"action": True, "partner": "健太, a joker", "companion": "花子, my older sister"}
    )
    system, data = (m["content"] for m in scene_prompt.build_messages(base))
    assert scene_prompt.SECOND_ACTOR in system and '"second_character": "花子, my older sister"' in data
    poked = base.model_copy(update={"poked": True, "target": "second"})
    system, data = (m["content"] for m in scene_prompt.build_messages(poked))
    assert scene_prompt.SECOND_POKED in system and '"learner_asked": "second_character"' in data
    alone = base.model_copy(update={"companion": None})
    system, data = (m["content"] for m in scene_prompt.build_messages(alone))
    assert "second_character" not in system + data


@pytest.mark.db
async def test_poke_the_one_you_name(api: httpx.AsyncClient, job_ctx: Any) -> None:
    from app.domain.scenes import ToolCall
    from tests.test_commands import _providers
    from tests.test_scenes import _exchange

    body = {"scenario": "free_conversation", "setup": {"friend": "My older sister.", "friend_name": "花子"}}
    sid = (await api.post("/api/v1/sessions", json=body)).json()["id"]
    await _exchange(api, job_ctx, sid, "こんにちは。")
    manager = _providers(api).scene_manager
    # The model names the wrong one; the server keeps to whom the learner asked.
    manager.action = ToolCall("act", {"who": "partner", "text": "腕を組みます。", "en": "Folds arms."})
    conversation = _providers(api).conversation
    conversation.reaction = "ふーん。"
    try:
        r = await api.post(f"/api/v1/sessions/{sid}/scene/poke", params={"who": "second"})
    finally:
        manager.action = None
        conversation.reaction = "（待つ）"
    assert r.status_code == 200, r.text
    asked = manager.action_inputs[-1]
    assert asked.target == "second" and asked.companion and asked.companion.startswith("花子")
    lines = [n["text"] for n in r.json()["scene"]["narrations"] if n["kind"] == "character"]
    assert lines[-1] == "花子が腕を組みます。"
    # The one who acted says something with it, in a turn of their own (ADR 049).
    said = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    reaction = next(t for t in said if t["id"] == r.json()["reaction_turn_id"])
    assert reaction["by_second"]

    alone = (await api.post("/api/v1/sessions", json={"scenario": "free_conversation"})).json()["id"]
    await _exchange(api, job_ctx, alone, "こんにちは。")
    r = await api.post(f"/api/v1/sessions/{alone}/scene/poke", params={"who": "second"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "cannot_direct"
    r = await api.post(f"/api/v1/sessions/{alone}/scene/poke", params={"who": "someone"})
    assert r.status_code == 422


@pytest.mark.db
async def test_after_replies_either_may_act(api: httpx.AsyncClient, job_ctx: Any) -> None:
    import dataclasses

    from app.domain.scenes import ToolCall
    from tests.test_analysis import with_providers
    from tests.test_commands import _providers
    from tests.test_scenes import _exchange

    body = {"scenario": "free_conversation", "setup": {"friend": "My older sister.", "friend_name": "花子"}}
    sid = (await api.post("/api/v1/sessions", json=body)).json()["id"]
    manager = _providers(api).scene_manager
    manager.action = ToolCall(
        "act", {"who": "second", "text": "髪を結び直します。", "en": "Reties her hair."}
    )
    ctx = with_providers(job_ctx, scene_manager=manager)
    ctx = dataclasses.replace(
        ctx,
        settings=ctx.settings.model_copy(
            update={"scene_action_min_replies": 1, "scene_narration_min_replies": 0}
        ),
    )
    try:
        for n in range(6):
            await _exchange(api, ctx, sid, f"そうだね、{n}回目。")
            if manager.action_inputs:
                break
    finally:
        manager.action = None
    asked = manager.action_inputs[-1]
    assert asked.companion and "who" in asked.tools[0]["function"]["parameters"]["required"]
    scene = (await api.get(f"/api/v1/sessions/{sid}/scene")).json()
    assert "花子が髪を結び直します。" in [n["text"] for n in scene["narrations"]]
