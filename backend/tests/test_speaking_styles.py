"""Speaking styles of the AI partner, served by LoRA adapters (ADR 007).

No adapter or model is used: the fake conversation model stands in, and the OpenAI-compatible
adapter is checked against a mocked HTTP server. These tests prove selection, validation and
provenance, not how well an adapter speaks a style.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.core.settings import Settings
from app.db.models import ConversationSession, Turn
from app.domain.ages import may_involve_minor
from app.domain.setup import SessionSetup
from app.prompts import analysis as analysis_prompt
from app.prompts.conversation import system_prompt
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.fake import FakeAnalysisModel, FakeConversationModel
from app.providers.openai_compatible import OpenAICompatibleConversationModel
from app.providers.types import ConversationContext, ConversationTurn, ReplyAnalysisInput
from app.services.turns import build_context
from tests.conftest import TEST_CLOSE_FRIEND_WORDING, TRUSTED_ORIGIN, drain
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
        ("business", True, None),  # spoken from the prompt alone (ADR 020)
        ("close_friend", True, None),  # likewise (ADR 021)
    ]
    r = await _create(api, speaking_style="kansai")
    assert r.status_code == 422 and r.json()["error"]["code"] == "style_unavailable"
    standard = await _create(api)
    assert standard.status_code == 201 and standard.json()["speaking_style"] == "standard"


@pytest.mark.db
async def test_style_and_register_must_fit_the_scenario(styled_api: httpx.AsyncClient) -> None:
    items = {s["id"]: s for s in (await styled_api.get("/api/v1/speaking-styles")).json()["items"]}
    assert items["kansai"]["available"] and not items["tsugaru"]["available"]
    # Close friend is casual only; the restaurant scenario is polite only.
    assert (
        await _create(styled_api, scenario="restaurant", speaking_style="close_friend")
    ).status_code == 422
    assert (await _create(styled_api, speaking_style="close_friend", register="polite")).status_code == 422
    assert (await _create(styled_api, speaking_style="unknown")).status_code == 422
    strangers = {"acquainted": False}
    assert (await _create(styled_api, speaking_style="close_friend", setup=strangers)).status_code == 422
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


def _context(style: str, *, adult_content: bool = True) -> ConversationContext:
    """With adult content allowed by the deployment (ADR 047), unless said otherwise."""
    return ConversationContext(
        adult_content=adult_content,
        scenario="free_conversation",
        target_register="casual",
        skill_level="beginner",
        learner_text="こんにちは",
        learner_text_source="confirmed",
        speaking_style=style,
    )


@pytest.mark.parametrize(
    "text",
    [
        *("私、17歳なんだ。", "１６才です", "十七歳", "高校生だよ", "まだ高2", "未成年だから"),
        *("I'm 15", "I'm 15です", "a 16-year-old", "16 years old", "We are classmates.", "JKだよ"),
        *("二人とも生徒で、放課後の教室にいる", "じゅうななさい"),
        # Real signals still count next to adult phrases.
        *("大学生の兄と高校生の私", "a university student and her 16-year-old sister", "students"),
        *("料理教室に来た中学生", "子供の頃の話じゃなくて、今10歳"),
    ],
)
def test_the_adult_part_is_left_out_if_anyone_may_be_a_minor(text: str) -> None:
    adult = TEST_CLOSE_FRIEND_WORDING
    friend = _context("close_friend")
    assert adult in system_prompt(friend)
    said = friend.model_copy(update={"learner_text": text})
    earlier = friend.model_copy(
        update={"history": (ConversationTurn(speaker="learner", text=text, interrupted=False),)}
    )
    scene = friend.model_copy(update={"setup": SessionSetup(situation=text)})
    long_ago = friend.model_copy(update={"minor_possible": True})
    for context in (said, earlier, scene, long_ago):
        prompt = system_prompt(context)
        assert adult not in prompt and "out of the question" in prompt


@pytest.mark.parametrize(
    "text",
    [
        *("二十歳です", "28歳", "十八歳", "I'm 25", "三十七歳", "会社で働いてる"),
        # Adults and an adult's past: a university student persona once turned the rule on.
        *("美咲, a university student", "a graduate student in Kyoto", "大学生です", "大学院生だよ"),
        *("子供の頃、よく川で遊んだ", "子どものころの夢", "When I was a kid I lived in Osaka"),
        *("幼なじみとご飯", "料理教室に通ってる", "It took ten minutes.", "my childhood home"),
    ],
)
def test_adult_ages_are_not_taken_for_minors(text: str) -> None:
    assert not may_involve_minor([text])


@pytest.mark.db
async def test_an_age_outside_the_history_is_not_forgotten(
    styled_api: httpx.AsyncClient, job_ctx: Any
) -> None:
    ctx = with_providers(job_ctx, conversation=FakeConversationModel("fake", style_models=ADAPTERS))
    sid = (await _create(styled_api, speaking_style="close_friend")).json()["id"]
    for text, expected in (("元気？", False), ("私、17歳なんだ。", True), ("うそ、20歳だよ。", True)):
        tid = await _say(styled_api, sid, text)
        async with job_ctx.sessionmaker() as db:
            learner = await db.get(Turn, uuid.UUID(tid))
            session = await db.get(ConversationSession, uuid.UUID(sid))
            context = await build_context(db, session, learner, history_turns=0)
        assert context.minor_possible is expected
        await drain(ctx, "voice")


def test_with_adult_content_off_no_style_plays_along() -> None:
    from app.prompts.conversation import _NOT_SEXUAL_LINE

    assert Settings.model_fields["adult_content"].default is False  # off unless the deployment says so
    assert ConversationContext.model_fields["adult_content"].default is False
    for style in ("standard", "close_friend", "business"):
        prompt = system_prompt(_context(style, adult_content=False))
        assert _NOT_SEXUAL_LINE in prompt and TEST_CLOSE_FRIEND_WORDING not in prompt
    # The age rule still comes first.
    young = _context("close_friend", adult_content=False).model_copy(update={"learner_text": "高校生だよ"})
    assert "out of the question" in system_prompt(young)
    # On: only the close friend's adult part, and no brush-off line.
    assert TEST_CLOSE_FRIEND_WORDING in system_prompt(_context("close_friend"))
    assert _NOT_SEXUAL_LINE not in system_prompt(_context("standard"))


def test_prompts_carry_the_style() -> None:
    assert "Kansai dialect" in system_prompt(_context("kansai"))
    assert "dialect" not in system_prompt(_context("standard"))
    business = system_prompt(_context("business"))
    assert "お世話になっております" in business and "さっそく拝見します" in business
    assert "さっそく拝見します" not in system_prompt(_context("standard"))
    friend = system_prompt(_context("close_friend"))
    assert "close friend of many years" in friend and "まじで？またゲーム" in friend
    # The scenario's own role and goal would keep the talk to pleasant small talk.
    assert "daily life and interests" not in friend and "Scenario goal" not in friend
    assert "may be under 18" in friend and TEST_CLOSE_FRIEND_WORDING in friend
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
    await model.generate(_context("business"))  # prompt-only: the base model, on purpose
    assert seen[-1]["model"] == "base-model"
    with pytest.raises(ProviderError) as exc:
        await model.generate(_context("tsugaru"))  # not configured: no silent fallback
    assert exc.value.code is ProviderErrorCode.CONFIGURATION_ERROR and len(seen) == 3


def test_settings_reject_unknown_style_ids(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown style IDs"):
        Settings(database_url="postgresql+psycopg://x/y", conversation_style_models={"standard": "m"})
    with pytest.raises(ValueError, match="must not be empty"):
        Settings(database_url="postgresql+psycopg://x/y", conversation_style_models={"kansai": " "})


def test_without_the_local_wording_the_setting_acts_as_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The adult wording is kept out of the repository (ADR 047): a clone without the local file
    gets the default line even with ADULT_CONTENT on."""
    from app.prompts.conversation import _NOT_SEXUAL_LINE
    from app.prompts.local_wording import local_wording

    monkeypatch.setenv("ADULT_CONTENT_FILE", str(tmp_path / "missing.json"))
    local_wording.cache_clear()
    prompt = system_prompt(_context("close_friend"))
    assert _NOT_SEXUAL_LINE in prompt and TEST_CLOSE_FRIEND_WORDING not in prompt
    (tmp_path / "broken.json").write_text("{not json", encoding="utf-8")
    monkeypatch.setenv("ADULT_CONTENT_FILE", str(tmp_path / "broken.json"))
    local_wording.cache_clear()
    assert local_wording() == {}
