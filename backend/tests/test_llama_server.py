"""LoRA adapters on llama-server (ADR 013), against a mocked server.

These tests prove which adapter settings each request carries, not what an adapter does.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.domain.scenes import SceneState
from app.providers import openai_compatible
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.openai_compatible import (
    OpenAICompatibleAnalysisModel,
    OpenAICompatibleConversationModel,
    OpenAICompatibleSceneManager,
)
from app.providers.registry import build_providers
from app.providers.style_models import planned_model_id
from app.providers.types import (
    ConversationContext,
    ObjectivesInput,
    ReplyAnalysisInput,
    SceneManagerInput,
    SessionAnalysisInput,
    SessionTitleInput,
)
from tests.conftest import make_settings

URL = "http://llm.test/v1"
LEVELS = {"beginner": "level-beginner-v3"}


class FakeLlamaServer:
    """Lists adapters and records every completion request body."""

    def __init__(self, *adapters: str) -> None:
        self.adapters = list(adapters)
        self.bodies: list[dict[str, Any]] = []
        self.listed = 0
        self.content = "はい。"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/lora-adapters":
            self.listed += 1
            return httpx.Response(
                200, json=[{"id": i, "path": f"/m/{a}.gguf", "scale": 1} for i, a in enumerate(self.adapters)]
            )
        assert request.url.path == "/v1/chat/completions"
        body = json.loads(request.content)
        self.bodies.append(body)
        if body["stream"]:
            event = {"model": "gemma", "choices": [{"delta": {"content": self.content}}]}
            return httpx.Response(200, text=f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n")
        return httpx.Response(
            200, json={"model": "gemma", "choices": [{"message": {"content": self.content}}]}
        )

    def strengths(self) -> dict[str, int]:
        """The last request's adapter strengths by name. Every loaded adapter must be stated."""
        stated = {entry["id"]: entry["scale"] for entry in self.bodies[-1]["lora"]}
        assert set(stated) == set(range(len(self.adapters)))
        return {name: stated[i] for i, name in enumerate(self.adapters)}


def _conversation(
    server: Callable[[httpx.Request], httpx.Response], *, llama_server: bool = True, **kw: Any
) -> OpenAICompatibleConversationModel:
    return OpenAICompatibleConversationModel(
        base_url=URL,
        model_id="gemma",
        api_key=None,
        timeout_seconds=5,
        max_tokens=100,
        temperature=0.7,
        llama_server=llama_server,
        transport=httpx.MockTransport(server),
        **kw,
    )


def _context(level: str = "beginner", style: str = "standard") -> ConversationContext:
    return ConversationContext(
        scenario="free_conversation",
        target_register="casual",
        skill_level=level,
        learner_text="こんにちは",
        learner_text_source="confirmed",
        speaking_style=style,
    )


async def _ignore(_: str) -> None: ...


@pytest.mark.parametrize("streamed", [False, True])
async def test_only_beginner_replies_use_the_adapter(streamed: bool) -> None:
    server = FakeLlamaServer("other", "level-beginner-v3")
    model = _conversation(server, level_adapters=LEVELS)

    async def reply(level: str) -> str:
        context = _context(level)
        out = await (model.stream(context, _ignore) if streamed else model.generate(context))
        return out.model_id

    assert await reply("beginner") == "gemma+level-beginner-v3"
    assert server.strengths() == {"other": 0, "level-beginner-v3": 1}
    assert await reply("intermediate") == "gemma"
    assert server.strengths() == {"other": 0, "level-beginner-v3": 0}


async def test_adapter_numbers_are_looked_up_again_after_a_restart() -> None:
    server = FakeLlamaServer("level-beginner-v3", "other")
    model = _conversation(server, level_adapters=LEVELS)
    await model.generate(_context())
    server.adapters.reverse()
    await model.generate(_context())
    assert server.strengths() == {"other": 0, "level-beginner-v3": 1}


async def test_a_configured_adapter_that_is_not_loaded_is_an_error() -> None:
    server = FakeLlamaServer("other")
    with pytest.raises(ProviderError) as exc:
        await _conversation(server, level_adapters=LEVELS).generate(_context())
    assert exc.value.code is ProviderErrorCode.CONFIGURATION_ERROR and not exc.value.retryable
    assert server.bodies == []  # no reply in different Japanese
    await _conversation(server).generate(_context())  # none configured: the plain model is normal


async def test_a_speaking_style_is_an_adapter_here_and_replaces_the_level_adapter() -> None:
    server = FakeLlamaServer("level-beginner-v3", "kansai-v1")
    model = _conversation(server, level_adapters=LEVELS, style_models={"kansai": "kansai-v1"})
    reply = await model.generate(_context(style="kansai"))
    assert (server.bodies[-1]["model"], reply.model_id) == ("gemma", "gemma+kansai-v1")
    assert server.strengths() == {"level-beginner-v3": 0, "kansai-v1": 1}


async def test_blending_keeps_the_level_adapter_on_with_a_style(tmp_path: Path) -> None:
    server = FakeLlamaServer("level-beginner-v3", "kansai-v1", "other")
    styles = {"kansai": "kansai-v1"}
    model = _conversation(server, level_adapters=LEVELS, style_models=styles, blend_adapters=True)
    both = "gemma+level-beginner-v3+kansai-v1"
    assert (await model.generate(_context(style="kansai"))).model_id == both
    assert server.strengths() == {"level-beginner-v3": 1, "kansai-v1": 1, "other": 0}
    # A level without an adapter, and standard Japanese, are as before.
    assert (await model.generate(_context("advanced", style="kansai"))).model_id == "gemma+kansai-v1"
    assert (await model.generate(_context())).model_id == "gemma+level-beginner-v3"
    # Business Japanese is prompt-only and needs its set phrases: no adapter at all (ADR 020).
    assert (await model.generate(_context(style="business"))).model_id == "gemma"
    settings = make_settings(
        tmp_path, **LLAMA, conversation_style_models=styles, conversation_blend_adapters=True
    )
    assert planned_model_id(settings, style="kansai", level="beginner") == both


async def test_other_servers_never_see_adapter_settings() -> None:
    server = FakeLlamaServer()
    await _conversation(server, llama_server=False).generate(_context())
    assert "lora" not in server.bodies[-1] and server.listed == 0


def _analysis(server: FakeLlamaServer) -> OpenAICompatibleAnalysisModel:
    return OpenAICompatibleAnalysisModel(
        base_url=URL,
        model_id="gemma",
        api_key=None,
        timeout_seconds=5,
        max_tokens=100,
        temperature=0,
        llama_server=True,
        transport=httpx.MockTransport(server),
    )


def _scene(server: FakeLlamaServer) -> OpenAICompatibleSceneManager:
    return OpenAICompatibleSceneManager(
        base_url=URL,
        model_id="gemma",
        api_key=None,
        timeout_seconds=5,
        llama_server=True,
        transport=httpx.MockTransport(server),
    )


BACKGROUND: dict[str, Callable[[FakeLlamaServer], Awaitable[object]]] = {
    "analyze_reply": lambda s: _analysis(s).analyze_reply(
        ReplyAnalysisInput(
            turn_id="t", revision_no=1, text="はい", scenario="free_conversation", target_register="casual"
        )
    ),
    "analyze_session": lambda s: _analysis(s).analyze_session(
        SessionAnalysisInput(session_id="s", scenario="free_conversation", target_register="casual", turns=())
    ),
    "title_session": lambda s: _analysis(s).title_session(
        SessionTitleInput(session_id="s", scenario="free_conversation", turns=(), language="en")
    ),
    "manage": lambda s: _scene(s).manage(
        SceneManagerInput(
            session_id="s",
            scenario="restaurant",
            target_register="polite",
            state=SceneState(),
            turns=(),
            tools=(),
        )
    ),
    "generate_objectives": lambda s: _scene(s).generate_objectives(
        ObjectivesInput(
            scenario="free_conversation", target_register="casual", skill_level="beginner", language="en"
        )
    ),
}


@pytest.mark.parametrize("call", BACKGROUND)
async def test_every_other_role_turns_all_adapters_off(call: str) -> None:
    server = FakeLlamaServer("level-beginner-v3", "other")
    server.content = "not json"  # so structured calls also send their repair request
    try:
        await BACKGROUND[call](server)
    except ProviderError as exc:
        assert exc.code is ProviderErrorCode.INVALID_RESPONSE
    assert len(server.bodies) == (2 if call in ("analyze_reply", "analyze_session", "title_session") else 1)
    off = [{"id": 0, "scale": 0}, {"id": 1, "scale": 0}]
    assert [b["lora"] for b in server.bodies] == [off] * len(server.bodies)


def test_roles_have_no_other_way_to_call_chat_completions() -> None:
    assert "chat/completions" not in Path(openai_compatible.__file__).read_text(encoding="utf-8")


LLAMA: dict[str, Any] = {
    "llama_server_base_url": "http://127.0.0.1:8095/v1",
    "conversation_provider": "openai_compatible",
    "conversation_base_url": "http://localhost:8095/v1/",
    "conversation_model": "gemma",
    "conversation_level_adapters": LEVELS,
    "analysis_provider": "openai_compatible",
    "analysis_base_url": "http://127.0.0.1:8095/v1",
    "scene_manager_provider": "openai_compatible",
    "scene_manager_base_url": "http://127.0.0.1:11434/v1",
}


def test_settings_decide_which_roles_state_adapters(tmp_path: Path) -> None:
    providers = build_providers(make_settings(tmp_path, **LLAMA))
    roles: tuple[Any, ...] = (providers.conversation, providers.analysis, providers.scene_manager)
    assert [r._client._llama_server for r in roles] == [True, True, False]


def test_settings_reject_unusable_level_adapters(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="unknown levels"):
        make_settings(tmp_path, **{**LLAMA, "conversation_level_adapters": {"novice": "a"}})
    with pytest.raises(ValueError, match="must not be empty"):
        make_settings(tmp_path, **{**LLAMA, "conversation_level_adapters": {"beginner": " "}})
    with pytest.raises(ValueError, match="needs CONVERSATION_BASE_URL on LLAMA_SERVER_BASE_URL"):
        make_settings(tmp_path, **{**LLAMA, "llama_server_base_url": None})


def test_a_reply_being_written_already_names_its_adapter(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, **LLAMA, conversation_style_models={"kansai": "kansai-v1"})
    assert planned_model_id(settings, style="standard", level="beginner") == "gemma+level-beginner-v3"
    assert planned_model_id(settings, style="standard", level="advanced") == "gemma"
    assert planned_model_id(settings, style="kansai", level="beginner") == "gemma+kansai-v1"
    assert planned_model_id(settings, style="business", level="beginner") == "gemma"
