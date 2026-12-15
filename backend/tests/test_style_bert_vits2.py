"""Style-Bert-VITS2 beside VOICEVOX (ADR 031): requests, routing and the offered voices. A mock
server stands in for tools/style-bert-vits2; nothing here judges how the voice sounds."""

from __future__ import annotations

import io
import json
import wave
from pathlib import Path

import httpx
import pytest

from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.fake import FakeSpeechSynthesizer
from app.providers.registry import build_providers
from app.providers.style_bert_vits2 import RoutedSpeechSynthesizer, StyleBertVits2SpeechSynthesizer
from tests.conftest import make_settings


def _wav() -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\0\0" * 441)
    return out.getvalue()


def _sbv2(handler: object) -> StyleBertVits2SpeechSynthesizer:
    return StyleBertVits2SpeechSynthesizer(
        base_url="http://sbv2.test",
        timeout_seconds=5,
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
    )


async def test_a_line_is_spoken_with_the_voice_and_credited() -> None:
    seen: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, content=_wav(), headers={"content-type": "audio/wav"})

    audio = await _sbv2(handler).synthesize("こんにちは。", voice="sbv2-jvnv-F1-jp")
    assert seen == [{"text": "こんにちは。", "voice": "jvnv-F1-jp"}]
    assert audio.audio.startswith(b"RIFF") and audio.voice == "sbv2-jvnv-F1-jp"
    assert audio.voice_label == "JVNV F1" and "CC BY-SA 4.0" in (audio.credit or "")


async def test_errors_are_typed() -> None:
    not_audio = _sbv2(lambda r: httpx.Response(200, content=b"{}"))
    with pytest.raises(ProviderError) as exc:
        await not_audio.synthesize("あ", voice="sbv2-jvnv-F1-jp")
    assert exc.value.code == ProviderErrorCode.INVALID_RESPONSE
    with pytest.raises(ProviderError) as exc:
        await not_audio.synthesize("あ", voice="14")
    assert exc.value.code == ProviderErrorCode.CONFIGURATION_ERROR


async def test_sbv2_voices_go_to_sbv2_and_the_rest_to_the_main_engine() -> None:
    sbv2 = _sbv2(lambda r: httpx.Response(200, content=_wav()))
    routed = RoutedSpeechSynthesizer(FakeSpeechSynthesizer("fake-tts"), sbv2)
    assert (await routed.synthesize("あ", voice="sbv2-jvnv-F1-jp")).provider == "style_bert_vits2"
    assert (await routed.synthesize("あ", voice="fake-voice-ja")).provider == "fake"


def test_its_voices_are_offered_only_when_configured(tmp_path: Path) -> None:
    plain = build_providers(make_settings(tmp_path))
    assert not any(v.id.startswith("sbv2-") for v in plain.tts_voices)
    both = build_providers(make_settings(tmp_path, sbv2_base_url="http://127.0.0.1:8096"))
    assert isinstance(both.tts, RoutedSpeechSynthesizer)
    assert [v.id for v in both.tts_voices if v.id.startswith("sbv2-")] == [
        "sbv2-jvnv-F1-jp",
        "sbv2-jvnv-F2-jp",
        "sbv2-jvnv-M1-jp",
    ]
    assert len(both.tts_voices) == len(plain.tts_voices) + 3
