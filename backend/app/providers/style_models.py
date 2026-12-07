"""Which model serves a conversation in a given speaking style (ADR 007)."""

from __future__ import annotations

from collections.abc import Mapping

from app.domain.styles import STANDARD
from app.providers.errors import ProviderError, ProviderErrorCode


def model_for_style(style_models: Mapping[str, str], base_model: str, style: str, *, provider: str) -> str:
    """The base model for ``standard``; otherwise the style's adapter model. A style without a
    configured adapter is a configuration error (not retried): there is no silent fallback to
    the base model, which would not speak the style the learner chose."""
    if style == STANDARD:
        return base_model
    model = style_models.get(style)
    if not model:
        raise ProviderError(
            ProviderErrorCode.CONFIGURATION_ERROR,
            role="conversation",
            provider=provider,
            message=f"no adapter model is configured for speaking style {style!r}",
        )
    return model
