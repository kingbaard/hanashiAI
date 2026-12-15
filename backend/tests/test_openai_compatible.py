"""OpenAI-compatible conversation adapter (ADR 003): request shape and typed error mapping."""

import json

import httpx
import pytest

from app.prompts.conversation import PROMPT_VERSION
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.openai_compatible import OpenAICompatibleConversationModel
from app.providers.types import ConversationContext, ConversationTurn

CTX = ConversationContext(
    scenario="restaurant",
    target_register="polite",
    skill_level="beginner",
    history=(
        ConversationTurn(speaker="learner", text="こんにちは"),
        ConversationTurn(speaker="assistant", text="いらっしゃいませ"),
    ),
    learner_text="メニューをください。",
    learner_text_source="confirmed",
)


def _ok(content: str = "はい、どうぞ。", **extra: object) -> dict[str, object]:
    return {
        "id": "chatcmpl-1",
        "model": "qwen2.5:7b-instruct",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 47, "completion_tokens": 12},
        **extra,
    }


def _model(
    handler: object, api_key: str | None = None, reasoning_effort: str | None = None
) -> OpenAICompatibleConversationModel:
    return OpenAICompatibleConversationModel(
        base_url="http://llm.test/v1",
        model_id="qwen2.5:7b-instruct",
        api_key=api_key,
        timeout_seconds=5,
        max_tokens=123,
        temperature=0.5,
        reasoning_effort=reasoning_effort,
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
    )


async def test_request_shape_and_reply() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_ok())

    reply = await _model(handler).generate(CTX)
    assert reply.text == "はい、どうぞ。"
    assert (reply.provider, reply.model_id, reply.prompt_version) == (
        "openai_compatible",
        "qwen2.5:7b-instruct",
        PROMPT_VERSION,
    )
    assert reply.usage is not None and (reply.usage.input_units, reply.usage.output_units) == (47, 12)
    assert reply.provider_request_id == "chatcmpl-1"

    [request] = seen
    assert str(request.url) == "http://llm.test/v1/chat/completions"
    assert "authorization" not in request.headers  # keyless local server
    body = json.loads(request.content)
    assert body["model"] == "qwen2.5:7b-instruct"
    assert (body["max_tokens"], body["temperature"], body["stream"]) == (123, 0.5, False)
    roles = [m["role"] for m in body["messages"]]
    assert roles == ["system", "user", "assistant", "user"]
    assert body["messages"][-1]["content"] == "メニューをください。"
    assert "です・ます" in body["messages"][0]["content"]


async def test_reasoning_effort_is_sent_only_when_configured() -> None:
    """ADR 010: a thinking model (Gemma 4) must not deliberate before a live reply."""
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        if seen[-1]["stream"]:
            body = _sse(_delta("はい。"))
            return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json=_ok())

    await _model(handler).generate(CTX)
    await _model(handler, reasoning_effort="none").generate(CTX)
    await _collect(_model(handler, reasoning_effort="none"))
    assert "reasoning_effort" not in seen[0]
    assert seen[1]["reasoning_effort"] == "none" and seen[2]["reasoning_effort"] == "none"


async def test_a_thinking_partner_is_asked_to_think_with_room_for_it() -> None:
    """ADR 038: only when the learner chose it and the server is set up for it."""
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        if seen[-1]["stream"]:
            body = _sse(_delta("はい。"))
            return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json=_ok())

    thinking = CTX.model_copy(update={"thinking": True})
    plain = _model(handler, reasoning_effort="none")
    await plain.generate(thinking)  # not set up for it: no change
    able = OpenAICompatibleConversationModel(
        base_url="http://llm.test/v1",
        model_id="gemma",
        api_key=None,
        timeout_seconds=5,
        max_tokens=123,
        temperature=0.5,
        reasoning_effort="none",
        thinking_effort="medium",
        thinking_tokens=1000,
        transport=httpx.MockTransport(handler),
    )
    await able.generate(CTX)  # not chosen: no change
    await able.generate(thinking)
    await _collect(able, thinking)
    assert [(b["reasoning_effort"], b["max_tokens"]) for b in seen] == [
        ("none", 123),
        ("none", 123),
        ("medium", 1123),
        ("medium", 1123),
    ]


async def test_api_key_sent_as_bearer() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=_ok())

    await _model(handler, api_key="sk-test").generate(CTX)
    assert seen[0].headers["authorization"] == "Bearer sk-test"


async def test_strips_inline_reasoning() -> None:
    reply = await _model(
        lambda r: httpx.Response(200, json=_ok("<think>考え中</think>\nはい、どうぞ。"))
    ).generate(CTX)
    assert reply.text == "はい、どうぞ。"


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (429, ProviderErrorCode.RATE_LIMITED),
        (402, ProviderErrorCode.QUOTA_EXCEEDED),
        (401, ProviderErrorCode.CONFIGURATION_ERROR),
        (404, ProviderErrorCode.CONFIGURATION_ERROR),
        (500, ProviderErrorCode.UNAVAILABLE),
        (503, ProviderErrorCode.UNAVAILABLE),
        (504, ProviderErrorCode.TIMEOUT),
    ],
)
async def test_http_errors_are_typed(status: int, code: ProviderErrorCode) -> None:
    with pytest.raises(ProviderError) as exc:
        await _model(lambda r: httpx.Response(status, json={"error": "x"})).generate(CTX)
    assert exc.value.code is code
    assert exc.value.role == "conversation"


async def test_timeout_and_connection_errors() -> None:
    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ProviderError) as exc:
        await _model(timeout).generate(CTX)
    assert exc.value.code is ProviderErrorCode.TIMEOUT and exc.value.retryable
    with pytest.raises(ProviderError) as exc:
        await _model(refused).generate(CTX)
    assert exc.value.code is ProviderErrorCode.UNAVAILABLE and exc.value.retryable


@pytest.mark.parametrize(
    "body",
    [
        {"choices": []},
        {"choices": [{"message": {"content": None}}]},
        {"choices": [{"message": {"content": "   "}}]},
        {"choices": [{"message": {"content": "<think>only reasoning</think>"}}]},
        {"unexpected": True},
    ],
)
async def test_unusable_responses_are_invalid(body: dict[str, object]) -> None:
    with pytest.raises(ProviderError) as exc:
        await _model(lambda r: httpx.Response(200, json=body)).generate(CTX)
    assert exc.value.code is ProviderErrorCode.INVALID_RESPONSE
    assert not exc.value.retryable


async def test_non_json_body_is_invalid() -> None:
    with pytest.raises(ProviderError) as exc:
        await _model(lambda r: httpx.Response(200, text="<html>")).generate(CTX)
    assert exc.value.code is ProviderErrorCode.INVALID_RESPONSE


# --- streaming (ADR 005 slice 2) ---------------------------------------------------------


def _sse(*events: object, done: bool = True) -> bytes:
    lines = [f"data: {json.dumps(e, ensure_ascii=False)}\n\n" for e in events]
    return ("".join(lines) + ("data: [DONE]\n\n" if done else "")).encode()


def _delta(text: str) -> dict[str, object]:
    return {
        "id": "chatcmpl-s",
        "model": "qwen2.5:7b-instruct",
        "choices": [{"index": 0, "delta": {"content": text}}],
    }


async def _collect(
    model: OpenAICompatibleConversationModel, context: ConversationContext = CTX
) -> tuple[list[str], object]:
    deltas: list[str] = []

    async def on_delta(d: str) -> None:
        deltas.append(d)

    reply = await model.stream(context, on_delta)
    return deltas, reply


async def test_stream_request_and_deltas() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        body = _sse(
            _delta("はい、"),
            _delta("どうぞ。"),
            {"id": "chatcmpl-s", "choices": [], "usage": {"prompt_tokens": 40, "completion_tokens": 6}},
        )
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    deltas, reply = await _collect(_model(handler))
    sent = json.loads(seen[0].content)
    assert sent["stream"] is True and sent["stream_options"] == {"include_usage": True}
    assert deltas == ["はい、", "どうぞ。"]
    assert reply.text == "はい、どうぞ。"  # type: ignore[attr-defined]
    assert reply.provider_request_id == "chatcmpl-s"  # type: ignore[attr-defined]
    assert reply.usage.output_units == 6  # type: ignore[attr-defined]


async def test_stream_strips_reasoning_split_across_deltas() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_sse(_delta("<thi"), _delta("nk>hmm</th"), _delta("ink>はい。")))

    deltas, reply = await _collect(_model(handler))
    assert "".join(deltas) == "はい。" and reply.text == "はい。"  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    ("status", "code"), [(429, ProviderErrorCode.RATE_LIMITED), (503, ProviderErrorCode.UNAVAILABLE)]
)
async def test_stream_http_errors_are_typed(status: int, code: ProviderErrorCode) -> None:
    model = _model(lambda request: httpx.Response(status))
    with pytest.raises(ProviderError) as info:
        await _collect(model)
    assert info.value.code is code


@pytest.mark.parametrize(
    "body",
    [b"data: not json\n\n", _sse(), _sse(_delta("   "))],
    ids=["bad-json", "no-content", "blank"],
)
async def test_stream_unusable_is_invalid(body: bytes) -> None:
    model = _model(lambda request: httpx.Response(200, content=body))
    with pytest.raises(ProviderError) as info:
        await _collect(model)
    assert info.value.code is ProviderErrorCode.INVALID_RESPONSE


async def test_stream_connection_error_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(ProviderError) as info:
        await _collect(_model(handler))
    assert info.value.code is ProviderErrorCode.UNAVAILABLE
