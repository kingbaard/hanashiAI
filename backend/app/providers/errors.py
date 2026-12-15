"""Typed, normalized provider errors (TDD §2.1)."""

from __future__ import annotations

from enum import StrEnum


class ProviderErrorCode(StrEnum):
    RATE_LIMITED = "rate_limited"
    TIMEOUT = "timeout"
    INVALID_RESPONSE = "invalid_response"
    UNAVAILABLE = "unavailable"
    QUOTA_EXCEEDED = "quota_exceeded"
    CONFIGURATION_ERROR = "configuration_error"


_RETRYABLE = {
    ProviderErrorCode.RATE_LIMITED,
    ProviderErrorCode.TIMEOUT,
    ProviderErrorCode.UNAVAILABLE,
}


class ProviderError(Exception):
    """An error raised by any adapter. Messages must not contain user content or secrets."""

    def __init__(self, code: ProviderErrorCode, *, role: str, provider: str, message: str = ""):
        self.code = code
        self.role = role
        self.provider = provider
        # Set when a circuit breaker refused the call: seconds until the service is tried again
        # (ADR 040). Background jobs wait that long without spending an attempt.
        self.retry_after: float | None = None
        super().__init__(f"[{role}/{provider}] {code.value}: {message}".rstrip(": "))

    @property
    def retryable(self) -> bool:
        """Whether a *bounded* retry may be attempted. Callers own idempotency."""
        return self.code in _RETRYABLE
