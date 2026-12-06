"""Shared HTTP plumbing for adapters: client construction and typed error mapping.

Retries are NOT done here: the durable job owns bounded retries (TDD §5.2).
"""

from __future__ import annotations

from collections.abc import Awaitable
from typing import Any

import httpx

from app.providers.errors import ProviderError, ProviderErrorCode


def make_client(
    base_url: str,
    *,
    timeout_seconds: float,
    api_key: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=base_url.rstrip("/") + "/",
        headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
        timeout=httpx.Timeout(timeout_seconds, connect=min(5.0, timeout_seconds)),
        transport=transport,
    )


def status_error(status: int) -> ProviderErrorCode | None:
    """Typed error for a non-2xx status, or None for success."""
    if 200 <= status < 300:
        return None
    if status == 429:
        return ProviderErrorCode.RATE_LIMITED
    if status == 402:
        return ProviderErrorCode.QUOTA_EXCEEDED
    if status in (400, 401, 403, 404, 422):
        # Bad key, unknown model/voice, or request rejected: retrying will not help.
        return ProviderErrorCode.CONFIGURATION_ERROR
    if status in (408, 504):
        return ProviderErrorCode.TIMEOUT
    if status >= 500:
        return ProviderErrorCode.UNAVAILABLE
    return ProviderErrorCode.INVALID_RESPONSE


async def send(request: Awaitable[httpx.Response], *, role: str, provider: str) -> httpx.Response:
    """Await an httpx request and convert transport failures and error statuses to ProviderError."""
    try:
        response = await request
    except httpx.TimeoutException:
        raise ProviderError(
            ProviderErrorCode.TIMEOUT, role=role, provider=provider, message="request timed out"
        ) from None
    except httpx.TransportError as exc:
        raise ProviderError(
            ProviderErrorCode.UNAVAILABLE, role=role, provider=provider, message=type(exc).__name__
        ) from None
    code = status_error(response.status_code)
    if code is not None:
        raise ProviderError(code, role=role, provider=provider, message=f"HTTP {response.status_code}")
    return response


def json_body(response: httpx.Response, *, role: str, provider: str) -> Any:
    try:
        return response.json()
    except ValueError:
        raise ProviderError(
            ProviderErrorCode.INVALID_RESPONSE, role=role, provider=provider, message="response is not JSON"
        ) from None
