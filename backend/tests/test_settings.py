from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.settings import Settings
from tests.conftest import make_settings

REAL = {
    "asr_provider": "vendor-a",
    "asr_api_key": "k1",
    "conversation_provider": "vendor-b",
    "conversation_api_key": "k2",
    "analysis_provider": "vendor-c",
    "analysis_api_key": "k3",
    "tts_provider": "vendor-d",
    "tts_api_key": "k4",
    "scene_manager_provider": "vendor-e",
    "scene_manager_api_key": "k5",
    "dictionary_provider": "jamdict",
    "allowed_origins": "https://demo.invalid",
}


def test_defaults_use_fake_providers(tmp_path: Path) -> None:
    s = make_settings(tmp_path)
    for role in ("asr", "conversation", "analysis", "tts", "scene_manager"):
        assert s.role(role).is_fake


def test_roles_are_independently_configurable(tmp_path: Path) -> None:
    s = make_settings(tmp_path, analysis_model="analysis-strong", conversation_model="conv-fast")
    assert s.role("analysis").model_id == "analysis-strong"
    assert s.role("conversation").model_id == "conv-fast"


def test_rejects_non_psycopg_database_url(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="postgresql\\+psycopg"):
        make_settings(tmp_path, database_url="postgresql://u@h/db")


def test_production_rejects_fake_providers(tmp_path: Path) -> None:
    with pytest.raises(ValidationError) as exc:
        make_settings(tmp_path, app_env="production")
    msg = str(exc.value)
    assert "ANALYSIS_PROVIDER=fake is not allowed" in msg
    assert "DICTIONARY_PROVIDER=fake is not allowed" in msg


def test_production_requires_api_key_per_role(tmp_path: Path) -> None:
    values = dict(REAL, tts_api_key=None)
    with pytest.raises(ValidationError, match="TTS_API_KEY is required"):
        make_settings(tmp_path, app_env="production", **values)


def test_production_accepts_complete_config(tmp_path: Path) -> None:
    s = make_settings(tmp_path, app_env="production", **REAL)
    assert s.is_production


def test_secrets_are_not_rendered(tmp_path: Path) -> None:
    s = make_settings(tmp_path, analysis_api_key="super-secret-key-value")
    assert "super-secret-key-value" not in repr(s)
    assert "super-secret-key-value" not in str(s.model_dump())


def test_settings_reads_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u@h/db")
    monkeypatch.setenv("CONVERSATION_MODEL", "env-model")
    assert Settings().conversation_model == "env-model"


def test_empty_env_values_are_treated_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    """`.env.example` has blank keys such as `ASR_API_KEY=`; blank must not satisfy production checks."""
    for k, v in REAL.items():
        monkeypatch.setenv(k.upper(), v)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u@h/db")
    monkeypatch.setenv("ASR_API_KEY", "")
    with pytest.raises(ValidationError, match="ASR_API_KEY is required"):
        Settings()


def test_no_authentication_settings_exist(tmp_path: Path) -> None:
    """ADR 002: the MVP demo has no OIDC/session settings; stale values in .env are ignored."""
    s = make_settings(tmp_path, app_env="production", session_secret="x", oidc_client_id="y", **REAL)
    assert not any(name.startswith(("oidc_", "session_secret")) for name in type(s).model_fields)


def test_openai_compatible_requires_base_url(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="CONVERSATION_BASE_URL is required"):
        make_settings(tmp_path, conversation_provider="openai_compatible")
    s = make_settings(
        tmp_path, conversation_provider="openai_compatible", conversation_base_url="http://127.0.0.1:11434/v1"
    )
    assert s.role("conversation").provider == "openai_compatible"


def test_local_conversation_model_is_keyless_in_production(tmp_path: Path) -> None:
    """ADR 003: a local OpenAI-compatible server needs no key; other roles still do."""
    values = dict(
        REAL,
        conversation_provider="openai_compatible",
        conversation_base_url="http://host.docker.internal:11434/v1",
        conversation_api_key=None,
    )
    assert make_settings(tmp_path, app_env="production", **values).is_production


def test_lease_must_outlast_model_timeout(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="JOB_LEASE_SECONDS"):
        make_settings(tmp_path, job_lease_seconds=20, conversation_timeout_seconds=30)


def test_registry_builds_openai_compatible_adapter(tmp_path: Path) -> None:
    from app.providers.openai_compatible import OpenAICompatibleConversationModel
    from app.providers.registry import build_providers

    s = make_settings(
        tmp_path, conversation_provider="openai_compatible", conversation_base_url="http://127.0.0.1:11434/v1"
    )
    p = build_providers(s)
    assert isinstance(p.conversation, OpenAICompatibleConversationModel)
    assert p.analysis_config.provider == "fake"  # roles stay independent
