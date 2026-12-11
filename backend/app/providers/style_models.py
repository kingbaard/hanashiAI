"""Which model and adapter serve a conversation, from its speaking style (ADR 007) and level (ADR 013)."""

from __future__ import annotations

from collections.abc import Mapping

from app.core.settings import Settings
from app.domain.styles import STANDARD, needs_adapter
from app.providers.chat_client import adapter_model_id
from app.providers.errors import ProviderError, ProviderErrorCode


def model_for_style(style_models: Mapping[str, str], base_model: str, style: str, *, provider: str) -> str:
    """The base model for ``standard``; otherwise the style's adapter model. A prompt-only style
    (ADR 020) without one uses the base model too. Any other style without a configured adapter
    is a configuration error (not retried): there is no silent fallback to the base model, which
    would not speak the style the learner chose."""
    if style == STANDARD:
        return base_model
    model = style_models.get(style)
    if not model and not needs_adapter(style):
        return base_model
    if not model:
        raise ProviderError(
            ProviderErrorCode.CONFIGURATION_ERROR,
            role="conversation",
            provider=provider,
            message=f"no adapter model is configured for speaking style {style!r}",
        )
    return model


def select_model(
    base_model: str,
    *,
    style: str,
    level: str,
    style_models: Mapping[str, str],
    level_adapters: Mapping[str, str],
    llama_server: bool,
    provider: str,
    blend: bool = False,
) -> tuple[str, tuple[str, ...]]:
    """The model name to request and the adapters to switch on.

    On llama-server a style's configured name is an adapter of the one loaded model; elsewhere
    it is a model name. A level without an adapter uses the base model: unlike a style, the
    level instruction in the prompt is enough to serve it. A style replaces the level
    adapter, unless ``blend``: then both are on at full strength (ADR 013). A prompt-only style
    uses no adapter at all: the beginner adapter removes the set phrases it is chosen for (ADR 020).
    """
    name = model_for_style(style_models, base_model, style, provider=provider)
    level_adapter = (level_adapters[level],) if level in level_adapters else ()
    if style == STANDARD:
        return base_model, level_adapter
    if not llama_server or name == base_model:
        return name, ()
    return base_model, (*(level_adapter if blend else ()), name)


def planned_model_id(settings: Settings, *, style: str, level: str) -> str:
    """Provenance for a reply that is still being written. A reply the learner interrupts keeps
    it; a finished one records what the provider reports."""
    base = settings.conversation_model
    try:
        model, adapters = select_model(
            base,
            style=style,
            level=level,
            style_models=settings.conversation_style_models,
            level_adapters=settings.conversation_level_adapters,
            blend=settings.conversation_blend_adapters,
            llama_server=settings.on_llama_server(settings.conversation_base_url),
            provider=settings.conversation_provider,
        )
    except ProviderError:  # raised again, and handled, when the reply is requested
        return base
    return adapter_model_id(model, adapters)
