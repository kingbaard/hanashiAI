"""The one way LLM roles call Chat Completions, so adapter settings cannot be forgotten (ADR 013).

A llama-server started with LoRA adapters applies every one of them, at full strength, to a
request that does not mention them. Grammar feedback would then silently run through the
beginner adapter. So on that server ``ChatClient`` states the strength of every loaded adapter
on every request: 1 for those asked for, 0 for the rest. Other servers never see the field.
"""

from __future__ import annotations

from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.providers.breaker import Breaker
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.http import json_body, make_client, send


def adapter_model_id(model_id: str, adapters: Sequence[str]) -> str:
    """Provenance of a reply: the model, and the adapters that were on (the server omits them)."""
    return "+".join((model_id, *adapters))


class ChatClient:
    def __init__(
        self,
        *,
        role: str,
        provider: str,
        base_url: str,
        api_key: str | None,
        timeout_seconds: float,
        llama_server: bool = False,
        transport: httpx.AsyncBaseTransport | None = None,
        breaker: Breaker | None = None,
    ) -> None:
        self._role = role
        self._provider = provider
        self._llama_server = llama_server
        # The adapter list is at the server's root, not under the OpenAI-compatible /v1.
        root = urlsplit(base_url)
        self._adapters_url = f"{root.scheme}://{root.netloc}/lora-adapters"
        self._client = make_client(
            base_url, timeout_seconds=timeout_seconds, api_key=api_key, transport=transport, breaker=breaker
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def post(
        self, body: dict[str, Any], *, adapters: Sequence[str] = (), time_limit: float | None = None
    ) -> httpx.Response:
        """``time_limit``, if given, replaces the client's own for this request (a thinking reply)."""
        body = body | await self._adapter_settings(adapters)
        limit = httpx.USE_CLIENT_DEFAULT if time_limit is None else time_limit
        return await send(
            self._client.post("chat/completions", json=body, timeout=limit),
            role=self._role,
            provider=self._provider,
        )

    async def stream(
        self, body: dict[str, Any], *, adapters: Sequence[str] = (), time_limit: float | None = None
    ) -> AbstractAsyncContextManager[httpx.Response]:
        body = body | await self._adapter_settings(adapters)
        limit = httpx.USE_CLIENT_DEFAULT if time_limit is None else time_limit
        return self._client.stream("POST", "chat/completions", json=body, timeout=limit)

    async def _adapter_settings(self, adapters: Sequence[str]) -> dict[str, Any]:
        """Asked for on every request (a few ms): the server numbers adapters by load order and
        accepts unknown numbers without an error, so a remembered number could be wrong after a
        restart."""
        if not self._llama_server:
            if adapters:
                raise self._error(
                    ProviderErrorCode.CONFIGURATION_ERROR, f"adapters {list(adapters)} need llama-server"
                )
            return {}
        response = await send(self._client.get(self._adapters_url), role=self._role, provider=self._provider)
        data = json_body(response, role=self._role, provider=self._provider)
        try:
            loaded = {int(a["id"]): PurePosixPath(a["path"]).stem for a in data}
        except (KeyError, TypeError, ValueError):
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "unexpected adapter list") from None
        for adapter in adapters:
            if list(loaded.values()).count(adapter) != 1:
                raise self._error(
                    ProviderErrorCode.CONFIGURATION_ERROR,
                    f"adapter {adapter!r} is not loaded exactly once by the model server"
                    f" (loaded: {sorted(loaded.values())})",
                )
        return {"lora": [{"id": i, "scale": 1 if name in adapters else 0} for i, name in loaded.items()]}

    def _error(self, code: ProviderErrorCode, message: str) -> ProviderError:
        return ProviderError(code, role=self._role, provider=self._provider, message=message)
