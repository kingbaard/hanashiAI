"""VOICEVOX Engine adapter for TTS (ADR 004).

``POST /audio_query?text&speaker`` then ``POST /synthesis?speaker`` returns a WAV.
``voice`` is the VOICEVOX *style id*. Each character's terms require a credit such as
「VOICEVOX:冥鳴ひまり」; the adapter returns it so the UI can show it beside the audio.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.http import json_body, make_client, send
from app.providers.types import ProviderUsage, SynthesizedAudio

PROVIDER = "voicevox"


class VoicevoxSpeechSynthesizer:
    role = "tts"

    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._client = make_client(base_url, timeout_seconds=timeout_seconds, transport=transport)
        self._styles: dict[int, tuple[str, str]] | None = None  # style id -> (character, style)
        self._version: str | None = None
        self._lock = asyncio.Lock()

    def _error(self, code: ProviderErrorCode, message: str) -> ProviderError:
        return ProviderError(code, role=self.role, provider=PROVIDER, message=message)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def _catalog(self) -> tuple[str, dict[int, tuple[str, str]]]:
        async with self._lock:
            if self._styles is None or self._version is None:
                version = json_body(
                    await send(self._client.get("version"), role=self.role, provider=PROVIDER),
                    role=self.role,
                    provider=PROVIDER,
                )
                speakers: Any = json_body(
                    await send(self._client.get("speakers"), role=self.role, provider=PROVIDER),
                    role=self.role,
                    provider=PROVIDER,
                )
                try:
                    styles = {
                        int(style["id"]): (str(sp["name"]), str(style["name"]))
                        for sp in speakers
                        for style in sp["styles"]
                    }
                except (KeyError, TypeError, ValueError):
                    raise self._error(
                        ProviderErrorCode.INVALID_RESPONSE, "unexpected /speakers shape"
                    ) from None
                self._version, self._styles = str(version), styles
            return self._version, self._styles

    async def synthesize(self, text: str, *, voice: str) -> SynthesizedAudio:
        try:
            style_id = int(voice)
        except ValueError:
            raise self._error(ProviderErrorCode.CONFIGURATION_ERROR, "voice must be a style id") from None
        version, styles = await self._catalog()
        if style_id not in styles:
            raise self._error(ProviderErrorCode.CONFIGURATION_ERROR, f"unknown style id {style_id}")
        character, style = styles[style_id]

        query = json_body(
            await send(
                self._client.post("audio_query", params={"text": text, "speaker": style_id}),
                role=self.role,
                provider=PROVIDER,
            ),
            role=self.role,
            provider=PROVIDER,
        )
        response = await send(
            self._client.post("synthesis", params={"speaker": style_id}, json=query),
            role=self.role,
            provider=PROVIDER,
        )
        audio = response.content
        if not audio.startswith(b"RIFF") or len(audio) <= 44:
            raise self._error(ProviderErrorCode.INVALID_RESPONSE, "synthesis did not return WAV audio")
        return SynthesizedAudio(
            audio=audio,
            mime_type="audio/wav",
            provider=PROVIDER,
            model_id=f"voicevox-engine-{version}",
            voice=str(style_id),
            voice_label=f"{character}（{style}）",
            credit=f"VOICEVOX:{character}",
            usage=ProviderUsage(input_units=len(text), unit="characters"),
        )
