"""Centralized, validated runtime configuration.

All provider and model identifiers are configuration (FR-110, FR-111, NFR-10).
Provider credentials live only here, on the server; they are never sent to the
browser (FR-115).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal, get_args
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.domain.catalog import SkillLevel
from app.domain.styles import STANDARD, STYLES_BY_ID

AppEnv = Literal["development", "test", "production"]
ModelRole = Literal["asr", "conversation", "analysis", "tts", "scene_manager"]

FAKE_PROVIDER = "fake"
OPENAI_COMPATIBLE_PROVIDER = "openai_compatible"
VOICEVOX_PROVIDER = "voicevox"
# Local servers (Ollama, the Whisper server, VOICEVOX) are usually keyless (ADR 003, ADR 004).
KEYLESS_PROVIDERS = frozenset({OPENAI_COMPATIBLE_PROVIDER, VOICEVOX_PROVIDER})


def server_of(url: str | None) -> tuple[str, int | None]:
    """Host and port of a server URL, to tell whether two roles use the same server."""
    parts = urlsplit(url or "")
    host = parts.hostname or ""
    default = {"http": 80, "https": 443}.get(parts.scheme)
    return ("127.0.0.1" if host == "localhost" else host, parts.port or default)


@dataclass(frozen=True)
class ModelRoleConfig:
    """Provider/model selection for one inference role."""

    role: ModelRole
    provider: str
    model_id: str
    api_key: SecretStr | None

    @property
    def is_fake(self) -> bool:
        return self.provider == FAKE_PROVIDER


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=None, extra="ignore", case_sensitive=False, env_ignore_empty=True
    )

    app_env: AppEnv = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"

    database_url: str = Field(description="SQLAlchemy URL, e.g. postgresql+psycopg://...")
    # No authentication in the MVP demo (docs/adr/002): no OIDC or session-secret settings.

    # Per-role inference configuration. "fake" = deterministic fixture adapters.
    asr_provider: str = FAKE_PROVIDER
    asr_model: str = "fake-asr-v1"
    asr_api_key: SecretStr | None = None
    # openai_compatible ASR (ADR 004): e.g. tools/whisper-server at http://127.0.0.1:8090/v1.
    asr_base_url: str | None = None
    asr_timeout_seconds: float = Field(default=30.0, gt=0)
    conversation_provider: str = FAKE_PROVIDER
    conversation_model: str = "fake-conversation-v1"
    conversation_api_key: SecretStr | None = None
    # openai_compatible provider (ADR 003): e.g. Ollama at http://127.0.0.1:11434/v1.
    conversation_base_url: str | None = None
    conversation_timeout_seconds: float = Field(default=30.0, gt=0)
    conversation_max_tokens: int = Field(default=300, gt=0)
    conversation_temperature: float = Field(default=0.7, ge=0, le=2)
    # Optional ``reasoning_effort`` (e.g. "none"): a thinking model such as Gemma 4 must not
    # deliberate before a live reply (ADR 010); unset = not sent.
    conversation_reasoning_effort: str | None = None
    # A learner may choose a slower partner that thinks before replying (ADR 038): the effort sent
    # then (e.g. "medium"), with this many extra tokens for the hidden reasoning and this timeout.
    # Unset: the option is not offered.
    conversation_thinking_effort: str | None = None
    conversation_thinking_tokens: int = Field(default=2000, ge=100, le=32_000)
    conversation_thinking_timeout_seconds: float = Field(default=90.0, gt=0)
    # Bounded context window (TDD §5.3): the most recent turns that fit ``history_chars``, at most
    # ``history_turns``. A fixed 20 turns made the partner forget what was said ten exchanges ago;
    # 5000 characters is roughly 3000 Gemma tokens of Japanese, most whole sessions.
    conversation_history_turns: int = Field(default=200, ge=0, le=1000)
    conversation_history_chars: int = Field(default=5000, ge=200, le=200_000)
    # The session summary's conversation data, compact JSON (``session_summary.fit_input``): 9000
    # characters is about 4000 Gemma tokens, leaving room in an 8192-token window for the
    # instructions and the answer. A 63-reply session sent 18,758 and was refused.
    summary_input_chars: int = Field(default=9000, ge=1000, le=1_000_000)
    # Speaking-style LoRA adapters (ADR 007): style ID -> model name the conversation server
    # serves the adapter under, as JSON, e.g. {"kansai": "qwen2.5-kansai"}. Styles not listed
    # are shown to learners as unavailable.
    conversation_style_models: dict[str, str] = Field(default_factory=dict)
    # llama-server with LoRA adapters (ADR 013), e.g. http://127.0.0.1:8095/v1. Every LLM role
    # whose base URL is this server states each adapter's strength on every request; there,
    # CONVERSATION_STYLE_MODELS values are adapter names. Unset = no llama-server.
    llama_server_base_url: str | None = None
    # Skill level -> adapter (its file name without .gguf) for the partner's replies in standard
    # Japanese, e.g. {"beginner": "level-beginner-v3"}. Levels not listed use the plain model.
    conversation_level_adapters: dict[str, str] = Field(default_factory=dict)
    # With a speaking style: also keep the level's adapter on, both at full strength. Off = the
    # style replaces it.
    conversation_blend_adapters: bool = False
    analysis_provider: str = FAKE_PROVIDER
    analysis_model: str = "fake-analysis-v1"
    analysis_api_key: SecretStr | None = None
    # openai_compatible analysis (M6): a stronger model than the conversation one (FR-110).
    analysis_base_url: str | None = None
    analysis_timeout_seconds: float = Field(default=90.0, gt=0)  # must stay below JOB_LEASE_SECONDS
    analysis_max_tokens: int = Field(default=2000, gt=0)
    analysis_temperature: float = Field(default=0.0, ge=0, le=2)
    # json_schema: strict structured output; json_object: plain JSON mode for servers without it.
    analysis_response_format: Literal["json_schema", "json_object"] = "json_schema"
    # Optional ``reasoning_effort`` for thinking models (e.g. "none", "low", "high"); unset = not sent.
    analysis_reasoning_effort: str | None = None
    # The same for conversation titles only, which need no deliberation (e.g. "none" while
    # reply analysis keeps thinking on); unset = ANALYSIS_REASONING_EFFORT.
    analysis_title_reasoning_effort: str | None = None
    # The same for conversation summaries; unset = ANALYSIS_REASONING_EFFORT. "none" keeps hidden
    # reasoning from using up the output budget and cutting the JSON short (ADR 010).
    analysis_summary_reasoning_effort: str | None = None
    # Scene manager (ADR 009): reads each exchange and answers only with tool calls. A small
    # fast model is enough; the conversation model already loaded works (ADR 010: gemma4-12b-ctx8k).
    scene_manager_provider: str = FAKE_PROVIDER
    scene_manager_model: str = "fake-scene-manager-v1"
    scene_manager_api_key: SecretStr | None = None
    scene_manager_base_url: str | None = None
    scene_manager_timeout_seconds: float = Field(default=20.0, gt=0)
    scene_manager_temperature: float = Field(default=0.0, ge=0, le=2)
    scene_manager_reasoning_effort: str | None = None
    # At least this many AI replies between outside events (ADR 014), and between any narrated line and
    # something the partner does (ADR 024); 0 = never.
    scene_narration_min_replies: int = Field(default=3, ge=0, le=50)
    scene_action_min_replies: int = Field(default=2, ge=0, le=50)
    # Two partners (ADR 049): how many lines they may say to each other, one after another, before
    # it is the learner's turn again; each may also choose to say nothing. 0 = they never do.
    partner_exchanges: int = Field(default=2, ge=0, le=4)
    # Sexual subjects with the close-friend style, and sexual partner actions (ADR 021, 047). Off by
    # default: then no style plays along with anything sexual. Never on if anyone may be under 18.
    adult_content: bool = False
    # Recent turns the manager sees (the latest exchange is always included).
    scene_manager_history_turns: int = Field(default=8, ge=2, le=40)
    tts_provider: str = FAKE_PROVIDER
    tts_model: str = "fake-tts-v1"
    tts_voice: str = "fake-voice-ja"
    tts_api_key: SecretStr | None = None
    # voicevox TTS (ADR 004): engine at http://127.0.0.1:50021; TTS_VOICE is the style id.
    tts_base_url: str | None = None
    tts_timeout_seconds: float = Field(default=30.0, gt=0)
    # Experimental (ADR 031): a Style-Bert-VITS2 server (tools/style-bert-vits2) whose voices are
    # offered beside the main TTS provider's, e.g. http://127.0.0.1:8096. Unset: not used.
    sbv2_base_url: str | None = None
    # Embedding memory (ADR 041). "none" turns it off; "openai_compatible" calls /v1/embeddings
    # (e.g. llama-server --embeddings on the CPU at http://127.0.0.1:8097/v1).
    embedding_provider: Literal["none", "fake", "openai_compatible"] = "none"
    embedding_base_url: str | None = None
    embedding_model: str = "multilingual-e5-small"
    embedding_api_key: SecretStr | None = None
    embedding_timeout_seconds: float = Field(default=10.0, gt=0, le=60)  # indexing, in the background
    embedding_query_prefix: str = "query: "  # e5 models need these; others want ""
    embedding_passage_prefix: str = "passage: "
    # Recall on the reply path: one query embedding and an exact search, given up after this long.
    memory_recall_timeout_seconds: float = Field(default=1.0, gt=0, le=10)
    memory_recall_k: int = Field(default=3, ge=0, le=10)
    # How far a memory must stand above the query's baseline (similarity to everyday lines, see
    # app/services/memory.py) to be recalled. 0.055 from scripts/eval_memory.py (ADR 041).
    memory_min_margin: float = Field(default=0.055, ge=-1, le=1)
    # Across sessions: what the learner said in earlier sessions, for partners who know them.
    memory_long_term: bool = True
    memory_long_term_max_items: int = Field(default=2000, ge=0, le=20000)  # most recent, searched exactly

    # Circuit breakers (ADR 040): after this many failures in a row a service is not called for
    # BREAKER_OPEN_SECONDS, then one trial call is let through. 0 turns breakers off.
    breaker_failures_to_open: int = Field(default=5, ge=0, le=100)
    # A background job waits out an outage (service unreachable, or its breaker open) without
    # spending attempts for at most this long after it was queued; then it fails as usual (ADR 040).
    background_wait_max_seconds: float = Field(default=3600, gt=0)
    breaker_open_seconds: float = Field(default=30.0, gt=0, le=600)

    dictionary_provider: str = FAKE_PROVIDER
    jmdict_db_path: Path | None = None
    jmdict_version: str | None = None
    jmdict_content_sha256: str | None = None  # ADR 051: pin the built dictionary's content

    audio_storage_dir: Path = Path("/data/audio")
    max_audio_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    max_turn_seconds: int = Field(default=60, gt=0)
    # Live turn updates (ADR 005): how often an open event stream re-reads the database, and
    # when it gives up (the browser then falls back to polling).
    stream_poll_ms: int = Field(default=100, ge=20, le=2000)
    stream_max_seconds: int = Field(default=180, ge=10)
    min_turn_ms: int = Field(default=300, ge=0)
    max_session_spend_usd: Decimal = Field(default=Decimal("1.00"), ge=0)

    cors_origin: str | None = None

    # Browser origins allowed to send mutating /api/v1 requests (comma-separated).
    # With no authentication (ADR 002) this stops other web pages from driving the demo.
    allowed_origins: str = "http://localhost:8080,http://localhost:3000"

    # Container-local file holding only a timestamp; not user data.
    # Development/demo text input for turns (voice arrives in M3).
    enable_text_turns: bool = True

    # Durable job queue (TDD §5.2): separate capacity so analysis cannot starve replies.
    worker_voice_concurrency: int = Field(default=2, ge=1, le=32)
    worker_analysis_concurrency: int = Field(default=1, ge=1, le=32)
    # Scene manager jobs (ADR 009): their own lane, so they never wait behind analysis.
    worker_scene_concurrency: int = Field(default=1, ge=1, le=8)
    # Background model jobs on the conversation model's server (analysis, titles, summaries,
    # objectives) give way while a reply is being prepared: they do not start, and a running one
    # is stopped and redone. After being due this long a job stops giving way. 0 = off.
    worker_reply_hold_seconds: float = Field(default=30.0, ge=0, le=120)
    job_lease_seconds: int = Field(default=120, ge=5)
    job_max_attempts: int = Field(default=3, ge=1, le=10)
    job_retry_base_seconds: float = Field(default=2.0, gt=0)

    worker_heartbeat_path: Path = Path("/tmp/hanashi-worker-heartbeat")  # noqa: S108
    worker_poll_interval_seconds: float = Field(default=0.5, gt=0)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def allowed_origin_set(self) -> frozenset[str]:
        return frozenset(o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip())

    def role(self, role: ModelRole) -> ModelRoleConfig:
        return ModelRoleConfig(
            role=role,
            provider=getattr(self, f"{role}_provider"),
            model_id=getattr(self, f"{role}_model"),
            api_key=getattr(self, f"{role}_api_key"),
        )

    def on_llama_server(self, base_url: str | None) -> bool:
        return bool(self.llama_server_base_url) and server_of(base_url) == server_of(
            self.llama_server_base_url
        )

    @model_validator(mode="after")
    def _validate(self) -> Settings:
        if not self.database_url.startswith("postgresql+psycopg://"):
            raise ValueError("DATABASE_URL must use the postgresql+psycopg:// driver")
        if self.analysis_provider == OPENAI_COMPATIBLE_PROVIDER and not self.analysis_base_url:
            raise ValueError("ANALYSIS_BASE_URL is required for ANALYSIS_PROVIDER=openai_compatible")
        if self.scene_manager_provider == OPENAI_COMPATIBLE_PROVIDER and not self.scene_manager_base_url:
            raise ValueError(
                "SCENE_MANAGER_BASE_URL is required for SCENE_MANAGER_PROVIDER=openai_compatible"
            )
        if self.conversation_provider == OPENAI_COMPATIBLE_PROVIDER and not self.conversation_base_url:
            raise ValueError("CONVERSATION_BASE_URL is required for CONVERSATION_PROVIDER=openai_compatible")
        unknown = set(self.conversation_style_models) - (set(STYLES_BY_ID) - {STANDARD})
        if unknown:
            raise ValueError(
                f"CONVERSATION_STYLE_MODELS has unknown style IDs {sorted(unknown)}; "
                f"known: {sorted(set(STYLES_BY_ID) - {STANDARD})}"
            )
        if any(not m.strip() for m in self.conversation_style_models.values()):
            raise ValueError("CONVERSATION_STYLE_MODELS model names must not be empty")
        if self.conversation_level_adapters:
            unknown = set(self.conversation_level_adapters) - set(get_args(SkillLevel))
            if unknown:
                raise ValueError(
                    f"CONVERSATION_LEVEL_ADAPTERS has unknown levels {sorted(unknown)}; "
                    f"known: {sorted(get_args(SkillLevel))}"
                )
            if any(not a.strip() for a in self.conversation_level_adapters.values()):
                raise ValueError("CONVERSATION_LEVEL_ADAPTERS adapter names must not be empty")
            if self.conversation_provider != OPENAI_COMPATIBLE_PROVIDER or not self.on_llama_server(
                self.conversation_base_url
            ):
                raise ValueError(
                    "CONVERSATION_LEVEL_ADAPTERS needs CONVERSATION_BASE_URL on LLAMA_SERVER_BASE_URL"
                )
        if self.asr_provider == OPENAI_COMPATIBLE_PROVIDER and not self.asr_base_url:
            raise ValueError("ASR_BASE_URL is required for ASR_PROVIDER=openai_compatible")
        if self.tts_provider == VOICEVOX_PROVIDER:
            if not self.tts_base_url:
                raise ValueError("TTS_BASE_URL is required for TTS_PROVIDER=voicevox")
            if not self.tts_voice.isdigit():
                raise ValueError("TTS_VOICE must be a VOICEVOX style id (e.g. 14) for TTS_PROVIDER=voicevox")
        longest = max(
            self.conversation_timeout_seconds,
            self.asr_timeout_seconds,
            self.tts_timeout_seconds,
            self.analysis_timeout_seconds,
            self.scene_manager_timeout_seconds,
            self.conversation_thinking_timeout_seconds if self.conversation_thinking_effort else 0,
        )
        if self.job_lease_seconds <= longest:
            raise ValueError("JOB_LEASE_SECONDS must exceed every provider timeout (*_TIMEOUT_SECONDS)")
        if self.min_turn_ms >= self.max_turn_seconds * 1000:
            raise ValueError("MIN_TURN_MS must be below MAX_TURN_SECONDS")
        if "*" in self.allowed_origins:
            raise ValueError("ALLOWED_ORIGINS must list explicit origins, not '*'")
        if self.is_production:
            problems: list[str] = []
            if not self.allowed_origin_set or any(
                not o.startswith("https://") for o in self.allowed_origin_set
            ):
                problems.append("ALLOWED_ORIGINS must list the public https:// origin(s)")
            for role in ("asr", "conversation", "analysis", "tts", "scene_manager"):
                cfg = self.role(role)
                if cfg.is_fake:
                    problems.append(f"{role.upper()}_PROVIDER=fake is not allowed in production")
                elif cfg.api_key is None and cfg.provider not in KEYLESS_PROVIDERS:
                    problems.append(f"{role.upper()}_API_KEY is required in production")
            if self.dictionary_provider == FAKE_PROVIDER:
                problems.append("DICTIONARY_PROVIDER=fake is not allowed in production")
            if problems:
                raise ValueError("Invalid production configuration: " + "; ".join(problems))
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
