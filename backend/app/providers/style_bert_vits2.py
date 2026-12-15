"""Style-Bert-VITS2 adapter for TTS, experimental (ADR 031), beside VOICEVOX.

The local server in ``tools/style-bert-vits2`` takes ``POST /synthesize {text, voice, style}``
and returns a WAV. Its voices have IDs starting ``sbv2-``; ``RoutedSpeechSynthesizer`` sends those
here and every other voice to the main engine, so both can be chosen for a partner.

The JVNV voices are trained on the JVNV emotional speech corpus (CC BY-SA 4.0); the credit names
the corpus and the licence.
"""

from __future__ import annotations

import httpx

from app.domain.voices import Voice
from app.providers.breaker import Breaker
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.http import make_client, send
from app.providers.protocols import SpeechSynthesizer
from app.providers.types import ProviderUsage, SynthesizedAudio

PROVIDER = "style_bert_vits2"
PREFIX = "sbv2-"
_CREDIT = "Style-Bert-VITS2 / JVNV corpus (CC BY-SA 4.0)"

VOICES = (
    Voice(
        id=f"{PREFIX}jvnv-F1-jp",
        name="JVNV F1",
        description="Natural, expressive adult woman (Style-Bert-VITS2, experimental)",
        gender="female",
        age="adult",
        credit=_CREDIT,
    ),
    Voice(
        id=f"{PREFIX}jvnv-F2-jp",
        name="JVNV F2",
        description="Natural, expressive adult woman, a second speaker (Style-Bert-VITS2, experimental)",
        gender="female",
        age="adult",
        credit=_CREDIT,
    ),
    Voice(
        id=f"{PREFIX}jvnv-M1-jp",
        name="JVNV M1",
        description="Natural, expressive adult man (Style-Bert-VITS2, experimental)",
        gender="male",
        age="adult",
        credit=_CREDIT,
    ),
)
_LABELS = {v.id: v.name for v in VOICES}


class StyleBertVits2SpeechSynthesizer:
    role = "tts"

    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
        breaker: Breaker | None = None,
    ) -> None:
        self._client = make_client(
            base_url, timeout_seconds=timeout_seconds, transport=transport, breaker=breaker
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    def _error(self, code: ProviderErrorCode, message: str) -> ProviderError:
        return ProviderError(code, role=self.role, provider=PROVIDER, message=message)

    async def synthesize(self, text: str, *, voice: str) -> SynthesizedAudio:
        if not voice.startswith(PREFIX):
            raise self._error(ProviderErrorCode.CONFIGURATION_ERROR, f"not a {PREFIX} voice: {voice}")
        model = voice.removeprefix(PREFIX)
        response = await send(
            self._client.post("synthesize", json={"text": text, "voice": model}),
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
            model_id=f"style-bert-vits2-{model}",
            voice=voice,
            voice_label=_LABELS.get(voice, model),
            credit=_CREDIT,
            usage=ProviderUsage(input_units=len(text), unit="characters"),
        )


class RoutedSpeechSynthesizer:
    """The main engine, with ``sbv2-`` voices sent to Style-Bert-VITS2."""

    role = "tts"

    def __init__(self, main: SpeechSynthesizer, sbv2: StyleBertVits2SpeechSynthesizer) -> None:
        self.main = main
        self.sbv2 = sbv2

    async def aclose(self) -> None:
        for engine in (self.main, self.sbv2):
            close = getattr(engine, "aclose", None)
            if close is not None:
                await close()

    async def synthesize(self, text: str, *, voice: str) -> SynthesizedAudio:
        engine = self.sbv2 if voice.startswith(PREFIX) else self.main
        return await engine.synthesize(text, voice=voice)
