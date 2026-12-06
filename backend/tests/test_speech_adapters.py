"""OpenAI-compatible ASR and VOICEVOX TTS adapters (ADR 004) against mocked HTTP."""

import json
from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.openai_compatible import OpenAICompatibleSpeechRecognizer
from app.providers.voicevox import VoicevoxSpeechSynthesizer
from tests.audio_samples import wav
from tests.conftest import make_settings
from tests.test_settings import REAL


def _asr(handler: object, api_key: str | None = None) -> OpenAICompatibleSpeechRecognizer:
    return OpenAICompatibleSpeechRecognizer(
        base_url="http://asr.test/v1",
        model_id="kotoba-whisper-v2.0",
        api_key=api_key,
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
    )


async def test_asr_request_and_result() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"text": " 友達に映画を見ました。 ", "language": "ja", "duration": 2.4},
            headers={"x-request-id": "r1"},
        )

    result = await _asr(handler).transcribe(wav(0.5), mime_type="audio/wav")
    assert result.text == "友達に映画を見ました。"  # whitespace trimmed, content untouched
    assert (result.provider, result.model_id, result.provider_request_id) == (
        "openai_compatible",
        "kotoba-whisper-v2.0",
        "r1",
    )
    assert result.usage is not None and (result.usage.input_units, result.usage.unit) == (2, "seconds")
    [request] = seen
    assert str(request.url) == "http://asr.test/v1/audio/transcriptions"
    body = request.content
    assert b'name="model"\r\n\r\nkotoba-whisper-v2.0' in body
    assert b'name="language"\r\n\r\nja' in body
    assert b'filename="turn.wav"' in body
    assert b'name="prompt"' not in body  # no biasing prompt (ADR 004)
    assert "authorization" not in request.headers


async def test_asr_empty_text_is_returned_not_invented() -> None:
    result = await _asr(lambda r: httpx.Response(200, json={"text": "  "})).transcribe(
        b"x", mime_type="audio/wav"
    )
    assert result.text == ""


@pytest.mark.parametrize(
    ("response", "code"),
    [
        (httpx.Response(503), ProviderErrorCode.UNAVAILABLE),
        (httpx.Response(404, json={"detail": "model not enabled"}), ProviderErrorCode.CONFIGURATION_ERROR),
        (httpx.Response(429), ProviderErrorCode.RATE_LIMITED),
        (httpx.Response(200, text="not json"), ProviderErrorCode.INVALID_RESPONSE),
        (httpx.Response(200, json={"segments": []}), ProviderErrorCode.INVALID_RESPONSE),
    ],
)
async def test_asr_errors_are_typed(response: httpx.Response, code: ProviderErrorCode) -> None:
    with pytest.raises(ProviderError) as exc:
        await _asr(lambda r: response).transcribe(b"x", mime_type="audio/wav")
    assert exc.value.code is code and exc.value.role == "asr"


async def test_asr_connection_refused_is_unavailable() -> None:
    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ProviderError) as exc:
        await _asr(refused).transcribe(b"x", mime_type="audio/wav")
    assert exc.value.code is ProviderErrorCode.UNAVAILABLE and exc.value.retryable


SPEAKERS = [
    {"name": "冥鳴ひまり", "speaker_uuid": "u1", "styles": [{"name": "ノーマル", "id": 14}]},
    {"name": "No.7", "speaker_uuid": "u2", "styles": [{"name": "アナウンス", "id": 30}]},
]
WAV = wav(0.3, rate=24_000)


def voicevox_handler(calls: list[httpx.Request], *, synthesis: httpx.Response | None = None) -> object:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        path = request.url.path
        if path == "/version":
            return httpx.Response(200, json="0.26.2")
        if path == "/speakers":
            return httpx.Response(200, json=SPEAKERS)
        if path == "/audio_query":
            return httpx.Response(200, json={"accent_phrases": [], "speedScale": 1.0})
        if path == "/synthesis":
            return synthesis or httpx.Response(200, content=WAV, headers={"content-type": "audio/wav"})
        return httpx.Response(404)

    return handler


def _tts(handler: object) -> VoicevoxSpeechSynthesizer:
    return VoicevoxSpeechSynthesizer(
        base_url="http://tts.test",
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
    )


async def test_voicevox_synthesis_with_credit() -> None:
    calls: list[httpx.Request] = []
    tts = _tts(voicevox_handler(calls))
    audio = await tts.synthesize("はい、どうぞ。", voice="14")
    assert audio.audio == WAV and audio.mime_type == "audio/wav"
    assert (audio.provider, audio.model_id, audio.voice) == ("voicevox", "voicevox-engine-0.26.2", "14")
    assert audio.credit == "VOICEVOX:冥鳴ひまり"
    assert audio.voice_label == "冥鳴ひまり（ノーマル）"
    query = next(c for c in calls if c.url.path == "/audio_query")
    assert query.url.params["text"] == "はい、どうぞ。" and query.url.params["speaker"] == "14"
    synthesis = next(c for c in calls if c.url.path == "/synthesis")
    assert synthesis.url.params["speaker"] == "14"
    assert json.loads(synthesis.content) == {"accent_phrases": [], "speedScale": 1.0}

    await tts.synthesize("もう一度。", voice="14")
    assert sum(c.url.path == "/speakers" for c in calls) == 1  # catalog cached


@pytest.mark.parametrize("voice", ["99", "himari"])
async def test_voicevox_unknown_voice_is_configuration_error(voice: str) -> None:
    with pytest.raises(ProviderError) as exc:
        await _tts(voicevox_handler([])).synthesize("はい", voice=voice)
    assert exc.value.code is ProviderErrorCode.CONFIGURATION_ERROR and not exc.value.retryable


@pytest.mark.parametrize(
    ("synthesis", "code"),
    [
        (httpx.Response(200, content=b"<html>"), ProviderErrorCode.INVALID_RESPONSE),
        (httpx.Response(500), ProviderErrorCode.UNAVAILABLE),
        (httpx.Response(422, json={"detail": []}), ProviderErrorCode.CONFIGURATION_ERROR),
    ],
)
async def test_voicevox_errors_are_typed(synthesis: httpx.Response, code: ProviderErrorCode) -> None:
    with pytest.raises(ProviderError) as exc:
        await _tts(voicevox_handler([], synthesis=synthesis)).synthesize("はい", voice="14")
    assert exc.value.code is code and exc.value.role == "tts"


def test_speech_settings_validation(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="ASR_BASE_URL is required"):
        make_settings(tmp_path, asr_provider="openai_compatible")
    with pytest.raises(ValidationError, match="TTS_BASE_URL is required"):
        make_settings(tmp_path, tts_provider="voicevox", tts_voice="14")
    with pytest.raises(ValidationError, match="TTS_VOICE must be a VOICEVOX style id"):
        make_settings(tmp_path, tts_provider="voicevox", tts_base_url="http://x", tts_voice="himari")
    with pytest.raises(ValidationError, match="JOB_LEASE_SECONDS"):
        make_settings(tmp_path, asr_timeout_seconds=200, job_lease_seconds=120)


def test_registry_builds_local_speech_and_production_allows_keyless(tmp_path: Path) -> None:
    from app.providers.registry import build_providers

    local = {
        "asr_provider": "openai_compatible",
        "asr_base_url": "http://127.0.0.1:8090/v1",
        "asr_model": "kotoba-whisper-v2.0",
        "asr_api_key": None,
        "tts_provider": "voicevox",
        "tts_base_url": "http://127.0.0.1:50021",
        "tts_voice": "14",
        "tts_api_key": None,
    }
    providers = build_providers(make_settings(tmp_path, **local))
    assert isinstance(providers.asr, OpenAICompatibleSpeechRecognizer)
    assert isinstance(providers.tts, VoicevoxSpeechSynthesizer)
    assert providers.tts_voice == "14"
    assert make_settings(tmp_path, app_env="production", **{**REAL, **local}).is_production
