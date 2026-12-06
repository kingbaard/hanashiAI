"""Reject oversized request bodies before they are read (TDD §9: upload limits).

Multipart uploads must declare ``Content-Length`` (browsers always do for ``FormData``), so
the size is known before parsing; uvicorn then enforces that the body matches it. Caddy
applies an outer ``request_body max_size`` as well.
"""

from __future__ import annotations

import json

from starlette.types import ASGIApp, Receive, Scope, Send

MULTIPART_OVERHEAD_BYTES = 64 * 1024


class BodySizeLimitMiddleware:
    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        length = headers.get("content-length")
        is_multipart = headers.get("content-type", "").lower().startswith("multipart/")
        if length is None and is_multipart:
            await _reject(send, 411, "length_required", "uploads must include a Content-Length header")
            return
        if length is not None:
            try:
                size = int(length)
            except ValueError:
                await _reject(send, 400, "bad_request", "invalid Content-Length")
                return
            if size > self.max_bytes + MULTIPART_OVERHEAD_BYTES:
                await _reject(send, 413, "audio_too_large", f"uploads are limited to {self.max_bytes} bytes")
                return
        await self.app(scope, receive, send)


async def _reject(send: Send, status: int, code: str, message: str) -> None:
    body = json.dumps({"error": {"code": code, "message": message}}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})
