"""Speaking styles of the AI partner, served by LoRA adapters (ADR 007).

No adapter or model is used: the fake conversation model stands in, and the OpenAI-compatible
adapter is checked against a mocked HTTP server. These tests prove selection, validation and
provenance, not how well an adapter speaks a style.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.settings import Settings
from app.prompts import analysis as analysis_prompt
from app.prompts.conversation import system_prompt
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.fake import FakeAnalysisModel, FakeConversationModel
from app.providers.openai_compatible import OpenAICompatibleConversationModel
from app.providers.types import ConversationContext, ReplyAnalysisInput
from tests.conftest import TRUSTED_ORIGIN, drain
from tests.test_analysis import _say, with_providers

ADAPTERS = {"kansai": "fake-kansai-lora", "close_friend": "fake-friend-lora"}


@pytest.fixture
async def styled_api(client_factory: Any, migrated_db_url: str) -> AsyncIterator[httpx.AsyncClient]:
    async with client_factory(database_url=migrated_db_url, conversation_style_models=ADAPTERS) as client:
        client.headers["Origin"] = TRUSTED_ORIGIN
        yield client


async def _create(api: httpx.AsyncClient, **body: Any) -> httpx.Response:
    return await api.post("/api/v1/sessions", json={"scenario": "free_conversation", **body})


@pytest.mark.db
async def test_styles_without_an_adapter_are_listed_as_unavailable(api: httpx.AsyncClient) -> None:
    items = (await api.get("/api/v1/speaking-styles")).json()["items"]
    assert [(s["id"], s["available"], s["unavailable_reason"]) for s in items] == [
        ("standard", True, None),
        ("kansai", False, "adapter_not_configured"),
        ("tsugaru", False, "adapter_not_configured"),
        ("business", False, "adapter_not_configured"),
        ("close_friend", False, "adapter_not_configured"),
    ]
    r = await _create(api, speaking_style="kansai")
    assert r.status_code == 422 and r.json()["error"]["code"] == "style_unavailable"
    standard = await _create(api)
    assert standard.status_code == 201 and standard.json()["speaking_style"] == "standard"


@pytest.mark.db
async def test_style_and_register_must_fit_the_scenario(styled_api: httpx.AsyncClient) -> None:
    items = {s["id"]: s for s in (await styled_api.get("/api/v1/speaking-styles")).json()["items"]}
    assert items["kansai"]["available"] and not items["business"]["available"]
    # Close friend is casual only; the restaurant scenario is polite only.
    assert (
        await _create(styled_api, scenario="restaurant", speaking_style="close_friend")
    ).status_code == 422
    assert (await _create(styled_api, speaking_style="close_friend", register="polite")).status_code == 422
    assert (await _create(styled_api, speaking_style="unknown")).status_code == 422
    friend = await _create(styled_api, speaking_style="close_friend")
    assert friend.status_code == 201 and friend.json()["register"] == "casual"  # the shared register


@pytest.mark.db
async def test_a_styled_session_is_answered_by_its_adapter_and_analyzed_in_style(
    styled_api: httpx.AsyncClient, job_ctx: Any
) -> None:
    analyzer = FakeAnalysisModel("fake-analysis")
    ctx = with_providers(
        job_ctx, conversation=FakeConversationModel("fake-base", ADAPTERS), analysis=analyzer
    )
    sid = (await _create(styled_api, speaking_style="kansai")).json()["id"]
    await _say(styled_api, sid, "ほんまに楽しかったわ。")
    await drain(ctx, "voice")
    await drain(ctx, "analysis")

    export = (await styled_api.get(f"/api/v1/sessions/{sid}/export")).json()
    assert export["session"]["speaking_style"] == "kansai"
    [reply] = [t["assistant"] for t in export["turns"] if t["assistant"]]
    assert reply["model_id"] == "fake-kansai-lora"  # provenance names the adapter
    assert reply["text"] == "ほんまに？ もうちょい詳しく教えてや。"
    assert analyzer.inputs[-1].speaking_style == "kansai"


@pytest.mark.db
async def test_a_style_whose_adapter_was_removed_fails_instead_of_using_the_base_model(
    styled_api: httpx.AsyncClient, job_ctx: Any
) -> None:
    base_only = FakeConversationModel("fake-base")  # deployment without the adapter
    ctx = with_providers(job_ctx, conversation=base_only)
    sid = (await _create(styled_api, speaking_style="kansai")).json()["id"]
    tid = await _say(styled_api, sid, "こんにちは。")
    await drain(ctx, "voice")
    events = (await styled_api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["turn"]["status"] == "failed" and events["reply"] is None
    assert events["turn"]["error"]["code"] == "configuration_error"


def _context(style: str) -> ConversationContext:
    return ConversationContext(
        scenario="free_conversation",
        target_register="casual",
        skill_level="beginner",
        learner_text="こんにちは",
        learner_text_source="confirmed",
        speaking_style=style,
    )


def test_prompts_carry_the_style() -> None:
    assert "Kansai dialect" in system_prompt(_context("kansai"))
    assert "dialect" not in system_prompt(_context("standard"))
    data = analysis_prompt._data(
        ReplyAnalysisInput(
            turn_id="t",
            revision_no=1,
            text="あかんわ",
            scenario="free_conversation",
            target_register="casual",
            speaking_style="kansai",
        )
    )
    assert data["speaking_style"] == "Kansai-ben (関西弁)" and "あかん" in data["speaking_style_note"]
    standard = analysis_prompt.style_context("standard")
    assert standard == {}


async def test_openai_compatible_adapter_requests_the_adapter_model() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "ほんまか。"}}]})

    model = OpenAICompatibleConversationModel(
        base_url="http://llm.test/v1",
        model_id="base-model",
        api_key=None,
        timeout_seconds=5,
        max_tokens=100,
        temperature=0.7,
        style_models=ADAPTERS,
        transport=httpx.MockTransport(handler),
    )
    reply = await model.generate(_context("kansai"))
    assert seen[-1]["model"] == "fake-kansai-lora" and reply.model_id == "fake-kansai-lora"
    await model.generate(_context("standard"))
    assert seen[-1]["model"] == "base-model"
    with pytest.raises(ProviderError) as exc:
        await model.generate(_context("business"))  # not configured: no silent fallback
    assert exc.value.code is ProviderErrorCode.CONFIGURATION_ERROR and len(seen) == 2


def test_settings_reject_unknown_style_ids(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown style IDs"):
        Settings(database_url="postgresql+psycopg://x/y", conversation_style_models={"standard": "m"})
    with pytest.raises(ValueError, match="must not be empty"):
        Settings(database_url="postgresql+psycopg://x/y", conversation_style_models={"kansai": " "})
