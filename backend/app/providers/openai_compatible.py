"""OpenAI-compatible adapters (ADR 003, ADR 004): Chat Completions for the conversation role
and ``/audio/transcriptions`` for ASR.

Work with local servers (Ollama ``/v1``, llama.cpp, vLLM, LM Studio, ``tools/whisper-server``,
Speaches) and hosted OpenAI-compatible APIs. Plain ``httpx``; no vendor SDK.

Retries are NOT done here: the durable job owns bounded retries, so a retried call can
never create a second assistant turn (TDD §5.2).
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

import httpx

from app.prompts.conversation import PROMPT_VERSION, build_messages
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.http import json_body, make_client, send, status_error
from app.providers.protocols import DeltaCallback
from app.providers.types import AsrResult, ConversationContext, ConversationReply, ProviderUsage
from app.streaming.text import ThinkFilter

PROVIDER = "openai_compatible"
# Some local reasoning models emit hidden reasoning inline; it is never shown to learners.
_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL)


class OpenAICompatibleConversationModel:
    role = "conversation"

    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        api_key: str | None,
        timeout_seconds: float,
        max_tokens: int,
        temperature: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model_id = model_id
        self._timeout_seconds = timeout_seconds
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._client = make_client(
            base_url, timeout_seconds=timeout_seconds, api_key=api_key, transport=transport
        )

    def _error(self, code: ProviderErrorCode, message: str) -> ProviderError:
        return ProviderError(code, role=self.role, provider=PROVIDER, message=message)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def generate(self, context: ConversationContext) -> ConversationReply:
        body = {
            "model": self.model_id,
            "messages": build_messages(context),
            "max_tokens": self._max_tokens,
            "temperature": self._temperature,
            "stream": False,
        }
        response = await send(
            self._client.post("chat/completions", json=body), role=self.role, provider=PROVIDER
        )
        data = json_body(response, role=self.role, provider=PROVIDER)
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "unexpected response shape") from None
        if not isinstance(content, str):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "content is not text")
        text = _THINK_BLOCK.sub("", content).strip()
        if not text:
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "empty reply")

        usage: dict[str, Any] = data.get("usage") or {}
        return ConversationReply(
            text=text,
            provider=PROVIDER,
            model_id=str(data.get("model") or self.model_id),
            prompt_version=PROMPT_VERSION,
            provider_request_id=response.headers.get("x-request-id") or data.get("id"),
            usage=ProviderUsage(
                input_units=usage.get("prompt_tokens"),
                output_units=usage.get("completion_tokens"),
                unit="tokens",
            )
            if usage
            else None,
        )

    async def stream(self, context: ConversationContext, on_delta: DeltaCallback) -> ConversationReply:
        """Server-sent Chat Completions stream (``stream: true``). The whole call is bounded by
        the conversation timeout, not just each read."""
        body = {
            "model": self.model_id,
            "messages": build_messages(context),
            "max_tokens": self._max_tokens,
            "temperature": self._temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        think = ThinkFilter()
        parts: list[str] = []
        usage: dict[str, Any] = {}
        model, request_id = self.model_id, None

        async def emit(text: str) -> None:
            if text:
                parts.append(text)
                await on_delta(text)

        try:
            async with asyncio.timeout(self._timeout_seconds):
                async with self._client.stream("POST", "chat/completions", json=body) as response:
                    code = status_error(response.status_code)
                    if code is not None:
                        raise self._error(code, f"HTTP {response.status_code}")
                    request_id = response.headers.get("x-request-id")
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            event = json.loads(data)
                        except ValueError:
                            event = None
                        if not isinstance(event, dict):
                            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "bad stream event")
                        model = str(event.get("model") or model)
                        request_id = request_id or event.get("id")
                        usage = event.get("usage") or usage
                        choices = event.get("choices") or []
                        delta = (choices[0].get("delta") or {}).get("content") if choices else None
                        if isinstance(delta, str):
                            await emit(think.feed(delta))
        except TimeoutError:
            raise self._error(ProviderErrorCode.TIMEOUT, "stream timed out") from None
        except httpx.TimeoutException:
            raise self._error(ProviderErrorCode.TIMEOUT, "request timed out") from None
        except httpx.TransportError as exc:
            raise self._error(ProviderErrorCode.UNAVAILABLE, type(exc).__name__) from None
        await emit(think.flush())

        text = "".join(parts).strip()
        if not text:
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "empty reply")
        return ConversationReply(
            text=text,
            provider=PROVIDER,
            model_id=model,
            prompt_version=PROMPT_VERSION,
            provider_request_id=request_id,
            usage=ProviderUsage(
                input_units=usage.get("prompt_tokens"),
                output_units=usage.get("completion_tokens"),
                unit="tokens",
            )
            if usage
            else None,
        )


class OpenAICompatibleSpeechRecognizer:
    """``POST {base}/audio/transcriptions`` (multipart). The backend sends normalized WAV.

    No prompt is sent: a prompt biases Whisper-family models toward its own wording, and the
    learner's mistakes must survive transcription (ADR 004). An empty transcript is returned
    as-is; the caller decides that it means "no speech".
    """

    role = "asr"

    def __init__(
        self,
        *,
        base_url: str,
        model_id: str,
        api_key: str | None,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model_id = model_id
        self._client = make_client(
            base_url, timeout_seconds=timeout_seconds, api_key=api_key, transport=transport
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def transcribe(self, audio: bytes, *, mime_type: str, language: str = "ja") -> AsrResult:
        extension = {"audio/wav": "wav", "audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a"}.get(
            mime_type, "bin"
        )
        response = await send(
            self._client.post(
                "audio/transcriptions",
                files={"file": (f"turn.{extension}", audio, mime_type)},
                data={
                    "model": self.model_id,
                    "language": language,
                    "temperature": "0",
                    "response_format": "json",
                },
            ),
            role=self.role,
            provider=PROVIDER,
        )
        data = json_body(response, role=self.role, provider=PROVIDER)
        text = data.get("text") if isinstance(data, dict) else None
        if not isinstance(text, str):
            raise ProviderError(
                ProviderErrorCode.INVALID_RESPONSE, role=self.role, provider=PROVIDER, message="no text field"
            )
        duration = data.get("duration")
        return AsrResult(
            text=text.strip(),
            language=str(data.get("language") or language),
            provider=PROVIDER,
            model_id=self.model_id,
            provider_request_id=response.headers.get("x-request-id"),
            usage=ProviderUsage(input_units=round(duration), unit="seconds")
            if isinstance(duration, int | float)
            else None,
        )
