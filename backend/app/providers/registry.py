"""Builds the provider set from configuration (FR-110, FR-111, NFR-10).

Each role is resolved independently, so changing the analysis provider/model
cannot change the conversation provider/model. Real adapters: OpenAI-compatible
conversation (M2, ADR 003), ASR plus VOICEVOX TTS (M3, ADR 004), the local JMdict
dictionary (M5, ADR 006) and OpenAI-compatible reply analysis (M6). Unknown providers fail at startup with a
typed ``configuration_error`` rather than at request time.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from app.core.settings import (
    FAKE_PROVIDER,
    OPENAI_COMPATIBLE_PROVIDER,
    VOICEVOX_PROVIDER,
    ModelRoleConfig,
    Settings,
)
from app.domain.voices import Voice
from app.providers.breaker import Breaker, Breakers
from app.providers.embeddings import FakeEmbeddingModel, OpenAICompatibleEmbeddingModel
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.fake import (
    FAKE_VOICES,
    FakeAnalysisModel,
    FakeConversationModel,
    FakeDictionaryProvider,
    FakeSceneManager,
    FakeSpeechRecognizer,
    FakeSpeechSynthesizer,
)
from app.providers.jmdict import PROVIDER as JMDICT_PROVIDER
from app.providers.jmdict import JmdictDictionaryProvider
from app.providers.openai_compatible import (
    OpenAICompatibleAnalysisModel,
    OpenAICompatibleConversationModel,
    OpenAICompatibleSceneManager,
    OpenAICompatibleSpeechRecognizer,
)
from app.providers.protocols import (
    AnalysisModel,
    ConversationModel,
    DictionaryProvider,
    EmbeddingModel,
    SceneManager,
    SpeechRecognizer,
    SpeechSynthesizer,
)
from app.providers.style_bert_vits2 import VOICES as SBV2_VOICES
from app.providers.style_bert_vits2 import RoutedSpeechSynthesizer, StyleBertVits2SpeechSynthesizer
from app.providers.voicevox import VOICES as VOICEVOX_VOICES
from app.providers.voicevox import VoicevoxSpeechSynthesizer

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProviderSet:
    asr: SpeechRecognizer
    conversation: ConversationModel
    analysis: AnalysisModel
    tts: SpeechSynthesizer
    tts_voice: str
    dictionary: DictionaryProvider
    scene_manager: SceneManager
    asr_config: ModelRoleConfig
    conversation_config: ModelRoleConfig
    analysis_config: ModelRoleConfig
    tts_config: ModelRoleConfig
    scene_manager_config: ModelRoleConfig
    tts_voices: tuple[Voice, ...] = ()  # offered for the partner (ADR 019); empty: no choice
    breakers: Breakers | None = None  # this process's circuit breakers (ADR 040)
    embedding: EmbeddingModel | None = None  # the partner's memory (ADR 041); None: off


def _require(value: str | None, *, role: str, provider: str, name: str) -> str:
    if not value:  # also enforced by Settings validation
        raise ProviderError(
            ProviderErrorCode.CONFIGURATION_ERROR, role=role, provider=provider, message=f"{name} is not set"
        )
    return value


# The breakers of the ProviderSet being built (ADR 040). Factories take only settings, so
# build_providers sets this while it runs; each ProviderSet gets its own, so tests never share one.
_building: Breakers | None = None


def _breaker(url: str | None, role: str) -> Breaker | None:
    return _building.for_url(url, role) if _building else None


def _openai_compatible_asr(settings: Settings) -> SpeechRecognizer:
    key = settings.asr_api_key
    return OpenAICompatibleSpeechRecognizer(
        base_url=_require(
            settings.asr_base_url, role="asr", provider=OPENAI_COMPATIBLE_PROVIDER, name="ASR_BASE_URL"
        ),
        model_id=settings.asr_model,
        api_key=key.get_secret_value() if key else None,
        timeout_seconds=settings.asr_timeout_seconds,
        breaker=_breaker(settings.asr_base_url, "asr"),
    )


def _voicevox_tts(settings: Settings) -> SpeechSynthesizer:
    return VoicevoxSpeechSynthesizer(
        base_url=_require(settings.tts_base_url, role="tts", provider=VOICEVOX_PROVIDER, name="TTS_BASE_URL"),
        timeout_seconds=settings.tts_timeout_seconds,
        breaker=_breaker(settings.tts_base_url, "tts"),
    )


_ASR: dict[str, Callable[[Settings], SpeechRecognizer]] = {
    FAKE_PROVIDER: lambda s: FakeSpeechRecognizer(s.asr_model),
    OPENAI_COMPATIBLE_PROVIDER: _openai_compatible_asr,
}


def _openai_compatible_conversation(settings: Settings) -> ConversationModel:
    _require(
        settings.conversation_base_url,
        role="conversation",
        provider=OPENAI_COMPATIBLE_PROVIDER,
        name="CONVERSATION_BASE_URL",
    )
    key = settings.conversation_api_key
    return OpenAICompatibleConversationModel(
        base_url=settings.conversation_base_url or "",
        model_id=settings.conversation_model,
        api_key=key.get_secret_value() if key else None,
        timeout_seconds=settings.conversation_timeout_seconds,
        breaker=_breaker(settings.conversation_base_url, "conversation"),
        max_tokens=settings.conversation_max_tokens,
        temperature=settings.conversation_temperature,
        style_models=settings.conversation_style_models,
        reasoning_effort=settings.conversation_reasoning_effort,
        thinking_effort=settings.conversation_thinking_effort,
        thinking_tokens=settings.conversation_thinking_tokens,
        thinking_timeout_seconds=settings.conversation_thinking_timeout_seconds,
        level_adapters=settings.conversation_level_adapters,
        blend_adapters=settings.conversation_blend_adapters,
        llama_server=settings.on_llama_server(settings.conversation_base_url),
    )


_CONVERSATION: dict[str, Callable[[Settings], ConversationModel]] = {
    FAKE_PROVIDER: lambda s: FakeConversationModel(s.conversation_model, s.conversation_style_models),
    OPENAI_COMPATIBLE_PROVIDER: _openai_compatible_conversation,
}


def _openai_compatible_analysis(settings: Settings) -> AnalysisModel:
    key = settings.analysis_api_key
    return OpenAICompatibleAnalysisModel(
        base_url=settings.analysis_base_url or "",
        model_id=settings.analysis_model,
        api_key=key.get_secret_value() if key else None,
        timeout_seconds=settings.analysis_timeout_seconds,
        breaker=_breaker(settings.analysis_base_url, "analysis"),
        max_tokens=settings.analysis_max_tokens,
        temperature=settings.analysis_temperature,
        response_format=settings.analysis_response_format,
        reasoning_effort=settings.analysis_reasoning_effort,
        title_reasoning_effort=settings.analysis_title_reasoning_effort,
        summary_reasoning_effort=settings.analysis_summary_reasoning_effort,
        llama_server=settings.on_llama_server(settings.analysis_base_url),
    )


_ANALYSIS: dict[str, Callable[[Settings], AnalysisModel]] = {
    FAKE_PROVIDER: lambda s: FakeAnalysisModel(s.analysis_model),
    OPENAI_COMPATIBLE_PROVIDER: _openai_compatible_analysis,
}


def _openai_compatible_scene_manager(settings: Settings) -> SceneManager:
    key = settings.scene_manager_api_key
    return OpenAICompatibleSceneManager(
        base_url=_require(
            settings.scene_manager_base_url,
            role="scene_manager",
            provider=OPENAI_COMPATIBLE_PROVIDER,
            name="SCENE_MANAGER_BASE_URL",
        ),
        model_id=settings.scene_manager_model,
        api_key=key.get_secret_value() if key else None,
        timeout_seconds=settings.scene_manager_timeout_seconds,
        breaker=_breaker(settings.scene_manager_base_url, "scene_manager"),
        temperature=settings.scene_manager_temperature,
        reasoning_effort=settings.scene_manager_reasoning_effort,
        llama_server=settings.on_llama_server(settings.scene_manager_base_url),
    )


_SCENE_MANAGER: dict[str, Callable[[Settings], SceneManager]] = {
    FAKE_PROVIDER: lambda s: FakeSceneManager(s.scene_manager_model),
    OPENAI_COMPATIBLE_PROVIDER: _openai_compatible_scene_manager,
}
_TTS: dict[str, Callable[[Settings], SpeechSynthesizer]] = {
    FAKE_PROVIDER: lambda s: FakeSpeechSynthesizer(s.tts_model),
    VOICEVOX_PROVIDER: _voicevox_tts,
}


def _jmdict(settings: Settings) -> DictionaryProvider:
    """Local JMdict SQLite (M5, ADR 006). ``JMDICT_VERSION``, if set, pins the release, and
    ``JMDICT_CONTENT_SHA256`` the built content (ADR 051)."""
    if settings.jmdict_db_path is None:
        raise ProviderError(
            ProviderErrorCode.CONFIGURATION_ERROR,
            role="dictionary",
            provider=JMDICT_PROVIDER,
            message="JMDICT_DB_PATH is required (run scripts/import_jmdict.py)",
        )
    try:
        provider = JmdictDictionaryProvider(
            settings.jmdict_db_path, expected_content_sha256=settings.jmdict_content_sha256
        )
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise ProviderError(
            ProviderErrorCode.CONFIGURATION_ERROR,
            role="dictionary",
            provider=JMDICT_PROVIDER,
            message=str(exc),
        ) from None
    loaded = provider.get_version().dataset_version
    if settings.jmdict_version and settings.jmdict_version != loaded:
        raise ProviderError(
            ProviderErrorCode.CONFIGURATION_ERROR,
            role="dictionary",
            provider=JMDICT_PROVIDER,
            message=f"JMDICT_VERSION={settings.jmdict_version} but {settings.jmdict_db_path} is {loaded}",
        )
    if not provider.content_verified:
        log.warning(
            "JMdict file has no recorded content hash: import it again to check it at startup",
            extra={"content_sha256": provider.content_sha256},
        )
    return provider


_DICTIONARY: dict[str, Callable[[Settings], DictionaryProvider]] = {
    FAKE_PROVIDER: lambda s: FakeDictionaryProvider(),
    JMDICT_PROVIDER: _jmdict,
}


_TTS_VOICES: dict[str, tuple[Voice, ...]] = {FAKE_PROVIDER: FAKE_VOICES, VOICEVOX_PROVIDER: VOICEVOX_VOICES}


def _resolve_settings[T](
    registry: dict[str, Callable[[Settings], T]], cfg: ModelRoleConfig, settings: Settings
) -> T:
    factory = registry.get(cfg.provider)
    if factory is None:
        raise ProviderError(
            ProviderErrorCode.CONFIGURATION_ERROR,
            role=cfg.role,
            provider=cfg.provider,
            message=f"provider not available in this build (known: {sorted(registry)})",
        )
    return factory(settings)


def _embedding(settings: Settings, breakers: Breakers) -> EmbeddingModel | None:
    if settings.embedding_provider == "none":
        return None
    if settings.embedding_provider == "fake":
        return FakeEmbeddingModel(settings.embedding_model)
    url = _require(
        settings.embedding_base_url,
        role="embedding",
        provider=OPENAI_COMPATIBLE_PROVIDER,
        name="EMBEDDING_BASE_URL",
    )
    key = settings.embedding_api_key
    return OpenAICompatibleEmbeddingModel(
        base_url=url,
        model_id=settings.embedding_model,
        api_key=key.get_secret_value() if key else None,
        timeout_seconds=settings.embedding_timeout_seconds,
        query_prefix=settings.embedding_query_prefix,
        passage_prefix=settings.embedding_passage_prefix,
        breaker=breakers.for_url(url, "embedding"),
    )


def build_providers(settings: Settings) -> ProviderSet:
    global _building
    _building = Breakers(
        failures_to_open=settings.breaker_failures_to_open, open_seconds=settings.breaker_open_seconds
    )
    try:
        return _build(settings, _building)
    finally:
        _building = None


def _build(settings: Settings, breakers: Breakers) -> ProviderSet:
    asr_cfg = settings.role("asr")
    conv_cfg = settings.role("conversation")
    analysis_cfg = settings.role("analysis")
    tts_cfg = settings.role("tts")
    scene_cfg = settings.role("scene_manager")
    dict_factory = _DICTIONARY.get(settings.dictionary_provider)
    if dict_factory is None:
        raise ProviderError(
            ProviderErrorCode.CONFIGURATION_ERROR,
            role="dictionary",
            provider=settings.dictionary_provider,
            message=f"provider not available in this build (known: {sorted(_DICTIONARY)})",
        )
    tts = _resolve_settings(_TTS, tts_cfg, settings)
    voices = _TTS_VOICES.get(tts_cfg.provider, ())
    if settings.sbv2_base_url:  # experimental second engine (ADR 031)
        tts = RoutedSpeechSynthesizer(
            tts,
            StyleBertVits2SpeechSynthesizer(
                base_url=settings.sbv2_base_url,
                timeout_seconds=settings.tts_timeout_seconds,
                breaker=breakers.for_url(settings.sbv2_base_url, "tts"),
            ),
        )
        voices = (*voices, *SBV2_VOICES)
    return ProviderSet(
        asr=_resolve_settings(_ASR, asr_cfg, settings),
        conversation=_resolve_settings(_CONVERSATION, conv_cfg, settings),
        analysis=_resolve_settings(_ANALYSIS, analysis_cfg, settings),
        tts=tts,
        tts_voice=settings.tts_voice,
        dictionary=dict_factory(settings),
        scene_manager=_resolve_settings(_SCENE_MANAGER, scene_cfg, settings),
        asr_config=asr_cfg,
        conversation_config=conv_cfg,
        analysis_config=analysis_cfg,
        tts_config=tts_cfg,
        scene_manager_config=scene_cfg,
        tts_voices=voices,
        breakers=breakers,
        embedding=_embedding(settings, breakers),
    )
