"""Session objectives (ADR 011): generation, checks, fallback and check-off by the scene manager."""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx
import pytest

from app.domain.objectives import (
    MAX_OBJECTIVES,
    Objective,
    ObjectiveMet,
    clean_objectives,
    template_objectives,
)
from app.domain.scenes import SceneState, ToolCall, apply_calls, new_scene, tool_schemas
from app.prompts import objectives as objectives_prompt
from app.prompts import scene_manager as manager_prompt
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.fake import FakeConversationModel, FakeSceneManager
from app.providers.openai_compatible import OpenAICompatibleSceneManager
from app.providers.types import ConversationTurn, ObjectivesInput, SceneManagerInput
from tests.conftest import drain
from tests.test_analysis import _say, with_providers

SID = uuid.UUID("12345678-1234-4234-8234-123456789abc")
OBJECTIVES = (Objective(id="o1", text="Order a drink."), Objective(id="o2", text="Ask for the bill."))


# ------------------------------------------------------------------ domain


def test_model_objectives_are_cleaned_and_bounded() -> None:
    got = clean_objectives(
        [
            "1. Order a drink.",
            "  - Ask for  the bill ",
            "order a drink",
            "",
            "x" * 300,
            "Pay.",
            "Thank.",
            "Go.",
        ]
    )
    assert got is not None
    assert [o.text for o in got] == ["Order a drink.", "Ask for the bill", "Pay.", "Thank."]
    assert [o.id for o in got] == ["o1", "o2", "o3", "o4"] and len(got) == MAX_OBJECTIVES
    assert clean_objectives(["Only one.", "only one", "  "]) is None  # too few left


def test_template_objectives_are_reproducible_per_session() -> None:
    first = template_objectives("restaurant", SID, "en")
    assert first == template_objectives("restaurant", SID, "en") and len(first) == 3
    other = {template_objectives("restaurant", uuid.uuid4(), "en") for _ in range(20)}
    assert len(other) > 1  # varies between sessions
    ja = template_objectives("restaurant", SID, "ja")
    assert [o.id for o in ja] == ["o1", "o2", "o3"] and all("。" in o.text for o in ja)
    assert template_objectives("no_such_scenario", SID, "en")  # falls back to free conversation


def test_objectives_are_completed_only_through_checked_calls() -> None:
    state = SceneState()
    names = [t["function"]["name"] for t in tool_schemas(state, OBJECTIVES)]
    assert names[0] == "complete_objective"
    assert "complete_objective" not in [t["function"]["name"] for t in tool_schemas(state)]

    state, applied = apply_calls(
        state,
        (
            ToolCall("complete_objective", {"objective_id": "o1"}),
            ToolCall("complete_objective", {"objective_id": "o1"}),
            ToolCall("complete_objective", {"objective_id": "o9"}),
        ),
        reply_turn_id="reply-1",
        objectives=OBJECTIVES,
    )
    assert [(a.ok, a.note) for a in applied] == [
        (True, ""),
        (False, "objective already met"),
        (False, "no such objective"),
    ]
    assert state.objectives_met == (ObjectiveMet(objective_id="o1", turn_id="reply-1"),)
    # Only objectives not met yet are offered; none once all are met.
    [tool] = [t for t in tool_schemas(state, OBJECTIVES) if t["function"]["name"] == "complete_objective"]
    assert tool["function"]["parameters"]["properties"]["objective_id"]["enum"] == ["o2"]
    state, _ = apply_calls(
        state,
        (ToolCall("complete_objective", {"objective_id": "o2"}),),
        reply_turn_id="reply-2",
        objectives=OBJECTIVES,
    )
    assert "complete_objective" not in [t["function"]["name"] for t in tool_schemas(state, OBJECTIVES)]
    # A wrap-up is cleared each run; progress is kept.
    state, _ = apply_calls(state, (), reply_turn_id="reply-3", objectives=OBJECTIVES)
    assert state.met_ids() == {"o1", "o2"}
    # Without the session's objectives nothing can be completed.
    _, [rejected] = apply_calls(
        SceneState(), (ToolCall("complete_objective", {"objective_id": "o1"}),), reply_turn_id="r"
    )
    assert not rejected.ok


# ------------------------------------------------------------------ prompts and adapter


def _objectives_input(language: str = "en", restaurant: bool = True) -> ObjectivesInput:
    scene = new_scene("restaurant", SID)
    return ObjectivesInput(
        scenario="restaurant" if restaurant else "travel",
        target_register="polite",
        skill_level="beginner",
        language=language,
        restaurant=scene.restaurant if restaurant and scene else None,
    )


def test_objectives_prompt_uses_server_data_only() -> None:
    system, user = objectives_prompt.build_messages(_objectives_input())
    assert "exactly 3 objectives" in system["content"] and "in English" in system["content"]
    data = json.loads(user["content"].split("DATA:\n", 1)[1])
    assert set(data) == {"scenario", "register", "level", "shop", "menu"}
    assert data["menu"][0]["name"] and data["level"] == "beginner"
    system, user = objectives_prompt.build_messages(_objectives_input("ja", restaurant=False))
    assert "in Japanese" in system["content"] and "menu" not in user["content"]


def test_manager_prompt_lists_objectives_with_progress() -> None:
    state = SceneState(objectives_met=(ObjectiveMet(objective_id="o1", turn_id="r"),))
    context = SceneManagerInput(
        session_id="s",
        scenario="travel",
        target_register="polite",
        state=state,
        tools=tuple(tool_schemas(state, OBJECTIVES)),
        turns=(
            ConversationTurn(speaker="learner", text="お会計をお願いします。"),
            ConversationTurn(speaker="assistant", text="はい。"),
        ),
        objectives=OBJECTIVES,
    )
    system, user = manager_prompt.build_messages(context)
    assert "complete_objective" in system["content"] and "without being asked" in system["content"]
    data = json.loads(user["content"].split("DATA:\n", 1)[1])
    assert data["objectives"] == [
        {"objective_id": "o1", "text": "Order a drink.", "met": True},
        {"objective_id": "o2", "text": "Ask for the bill.", "met": False},
    ]
    # No objectives: no objectives key at all.
    no_obj = context.model_copy(update={"objectives": (), "state": SceneState()})
    system, user = manager_prompt.build_messages(no_obj)
    assert "objectives" not in json.loads(user["content"].removeprefix("DATA:\n"))
    # A model told about a tool it is not offered calls it anyway (seen with Gemma 4).
    assert "complete_objective" not in system["content"]


async def test_adapter_asks_for_json_objectives() -> None:
    seen: list[dict[str, Any]] = []
    content = '```json\n{"objectives": ["Order a drink.", 3, "Ask for the bill."]}\n```'

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"model": "served", "choices": [{"message": {"content": content}}]})

    model = OpenAICompatibleSceneManager(
        base_url="http://llm.test/v1",
        model_id="manager",
        api_key=None,
        timeout_seconds=5,
        reasoning_effort="none",
        transport=httpx.MockTransport(handler),
    )
    out = await model.generate_objectives(_objectives_input())
    assert out.texts == ("Order a drink.", "Ask for the bill.")
    assert (out.model_id, out.prompt_version) == ("served", objectives_prompt.PROMPT_VERSION)
    body = seen[-1]
    assert body["response_format"]["json_schema"]["schema"] == objectives_prompt.json_schema()
    assert body["reasoning_effort"] == "none" and body["temperature"] == objectives_prompt.TEMPERATURE
    assert "tools" not in body

    content = "Here are some goals: order food."
    with pytest.raises(ProviderError) as exc:
        await model.generate_objectives(_objectives_input())
    assert exc.value.code is ProviderErrorCode.INVALID_RESPONSE


# ------------------------------------------------------------------ pipeline


async def _create(api: httpx.AsyncClient, scenario: str, objectives: bool) -> str:
    r = await api.post("/api/v1/sessions", json={"scenario": scenario, "objectives": objectives})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def _objectives(api: httpx.AsyncClient, sid: str) -> Any:
    r = await api.get(f"/api/v1/sessions/{sid}/scene")
    assert r.status_code == 200, r.text
    return r.json()["objectives"]


@pytest.mark.db
async def test_objectives_are_written_in_the_background_and_ticked_off(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    manager = FakeSceneManager("fake-scene-manager")
    partner = FakeConversationModel("fake-conversation")
    ctx = with_providers(job_ctx, scene_manager=manager, conversation=partner)
    sid = await _create(api, "restaurant", objectives=True)

    pending = await _objectives(api, sid)  # the session exists before its objectives
    assert (pending["state"], pending["source"], pending["items"]) == ("pending", None, [])
    await drain(ctx, "scene")
    ready = await _objectives(api, sid)
    assert (ready["state"], ready["source"]) == ("ready", "model")
    assert [i["id"] for i in ready["items"]] == ["o1", "o2", "o3"]
    assert not any(i["met"] for i in ready["items"])
    assert ready["generator"]["is_fixture"] is True
    # The generator saw the session's real menu.
    [seen] = manager.objective_inputs
    assert seen.restaurant is not None and seen.skill_level and seen.language == "en"

    tid = await _say(api, sid, "目標1をやりました。")
    await drain(ctx, "voice")
    await drain(ctx, "scene")
    reply = (await api.get(f"/api/v1/turns/{tid}/events")).json()["reply"]["id"]
    items = (await _objectives(api, sid))["items"]
    assert [(i["id"], i["met"], i["met_turn_id"]) for i in items] == [
        ("o1", True, reply),
        ("o2", False, None),
        ("o3", False, None),
    ]
    assert manager.inputs[-1].objectives  # the manager was given them
    # The partner is not told the objectives.
    system = partner.inputs[-1]
    assert not hasattr(system, "objectives")
    assert ready["items"][0]["text"] not in json.dumps(system.model_dump(mode="json"), ensure_ascii=False)

    exported = (await api.get(f"/api/v1/sessions/{sid}/export")).json()
    assert exported["objectives"]["items"][0]["met"] is True
    assert exported["scene_versions"][-1]["state"]["objectives_met"] == [
        {"objective_id": "o1", "turn_id": reply}
    ]


@pytest.mark.db
async def test_failed_generation_falls_back_to_templates(api: httpx.AsyncClient, job_ctx: Any) -> None:
    ctx = with_providers(
        job_ctx, scene_manager=FakeSceneManager("fake", fail_with=ProviderErrorCode.INVALID_RESPONSE)
    )
    sid = await _create(api, "travel", objectives=True)
    await drain(ctx, "scene")
    got = await _objectives(api, sid)
    assert (got["state"], got["source"], got["generator"]) == ("ready", "template", None)
    expected = template_objectives("travel", uuid.UUID(sid), "en")
    assert [i["text"] for i in got["items"]] == [o.text for o in expected]


@pytest.mark.db
async def test_too_few_usable_objectives_also_fall_back(api: httpx.AsyncClient, job_ctx: Any) -> None:
    class OneObjective(FakeSceneManager):
        async def generate_objectives(self, context: ObjectivesInput) -> Any:
            out = await super().generate_objectives(context)
            return out.model_copy(update={"texts": ("Talk.", " talk ")})

    ctx = with_providers(job_ctx, scene_manager=OneObjective("fake"))
    sid = await _create(api, "free_conversation", objectives=True)
    await drain(ctx, "scene")
    assert (await _objectives(api, sid))["source"] == "template"


@pytest.mark.db
async def test_objectives_are_off_unless_asked_for(api: httpx.AsyncClient, job_ctx: Any) -> None:
    manager = FakeSceneManager("fake-scene-manager")
    ctx = with_providers(job_ctx, scene_manager=manager)
    sid = await _create(api, "restaurant", objectives=False)
    await drain(ctx, "scene")
    assert await _objectives(api, sid) is None and manager.objective_inputs == []
    r = await api.post("/api/v1/sessions", json={"scenario": "travel", "objectives": "yes please"})
    assert r.status_code == 422
