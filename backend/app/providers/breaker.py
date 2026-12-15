"""Circuit breakers for model and speech services (ADR 040).

A service that keeps failing is not called again for a while: calls fail at once with
``CircuitOpen`` instead of each waiting for its own timeout. After ``open_seconds`` one trial call
goes through; if it succeeds the breaker closes, otherwise it stays open for another period.

One breaker per service address (scheme, host and port), shared by every role that uses it: the
conversation model, scene manager and analysis model on one llama-server trip together, while
VOICEVOX and Whisper have their own. Breakers live in each process (the API and the worker trip
separately); nothing is stored.

Only the service's own failures count: no connection, a timeout before the response starts, or a
5xx status. Errors about the request itself (4xx, a bad tool call, an over-long prompt) do not, so
one bad input cannot shut everyone out. A stream that stalls after its headers is timed out above
the transport and is not counted.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Literal
from urllib.parse import urlsplit

import httpx

State = Literal["closed", "open", "half_open"]


class CircuitOpen(httpx.TransportError):
    """Raised instead of calling a service whose breaker is open; mapped to UNAVAILABLE."""

    def __init__(self, service: str, retry_after: float) -> None:
        self.service = service
        self.retry_after = retry_after
        super().__init__(f"circuit open for {service}; next trial in {retry_after:.0f} s")


class Breaker:
    def __init__(
        self,
        service: str,
        *,
        failures_to_open: int,
        open_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.service = service
        self.roles: set[str] = set()  # the roles that call it, for reporting without the address
        self.failures_to_open = failures_to_open
        self.open_seconds = open_seconds
        self._clock = clock
        self.failures = 0  # in a row
        self._opened_at: float | None = None
        self._trial = False  # a half-open trial call is in flight

    @property
    def state(self) -> State:
        if self._opened_at is None:
            return "closed"
        return "half_open" if self.retry_after() == 0 else "open"

    def retry_after(self) -> float:
        if self._opened_at is None:
            return 0.0
        return max(0.0, self._opened_at + self.open_seconds - self._clock())

    def before(self) -> None:
        """Let a call through, or raise ``CircuitOpen``. Single event loop: no lock needed."""
        if self._opened_at is None:
            return
        wait = self.retry_after()
        if wait > 0 or self._trial:
            raise CircuitOpen(self.service, wait or self.open_seconds)
        self._trial = True  # this call is the trial; others fail fast until it ends

    def success(self) -> None:
        self.failures, self._opened_at, self._trial = 0, None, False

    def failure(self) -> None:
        self.failures += 1
        if self._trial or self.failures >= self.failures_to_open:
            self._opened_at, self._trial = self._clock(), False

    def abandon(self) -> None:
        """A call ended without telling us anything (cancelled): free the trial slot."""
        self._trial = False


class BreakerTransport(httpx.AsyncBaseTransport):
    """Wraps the real transport, so every request of the client, streamed ones too, is counted."""

    def __init__(self, inner: httpx.AsyncBaseTransport, breaker: Breaker) -> None:
        self._inner = inner
        self.breaker = breaker

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.breaker.before()
        try:
            response = await self._inner.handle_async_request(request)
        except httpx.TransportError:  # includes timeouts
            self.breaker.failure()
            raise
        except BaseException:
            self.breaker.abandon()
            raise
        if response.status_code >= 500:
            self.breaker.failure()
        else:
            self.breaker.success()
        return response

    async def aclose(self) -> None:
        await self._inner.aclose()


class Breakers:
    """The breakers of one process, by service address. ``failures_to_open=0`` turns them off."""

    def __init__(self, *, failures_to_open: int, open_seconds: float) -> None:
        self.failures_to_open = failures_to_open
        self.open_seconds = open_seconds
        self._by_service: dict[str, Breaker] = {}

    def for_url(self, url: str | None, role: str) -> Breaker | None:
        if not url or self.failures_to_open <= 0:
            return None
        parts = urlsplit(url)
        service = f"{parts.scheme}://{parts.netloc}"
        if service not in self._by_service:
            self._by_service[service] = Breaker(
                service, failures_to_open=self.failures_to_open, open_seconds=self.open_seconds
            )
        breaker = self._by_service[service]
        breaker.roles.add(role)
        return breaker

    def all(self) -> list[Breaker]:
        return list(self._by_service.values())
