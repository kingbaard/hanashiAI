"""Samples of the voices a partner can have (ADR 019)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Path, Request, Response

from app.api.deps import CurrentUser
from app.api.errors import error_responses
from app.services import voices

router = APIRouter(prefix="/voices", tags=["voices"])


@router.get(
    "/{voice_id}/sample",
    operation_id="getVoiceSample",
    response_class=Response,
    responses={200: {"content": {"audio/wav": {}}, "description": "WAV audio"}, **error_responses(404, 503)},
)
async def get_voice_sample(
    request: Request, voice_id: Annotated[str, Path(max_length=64)], user: CurrentUser
) -> Response:
    """A short fixed phrase spoken in this voice."""
    state = request.app.state
    audio = await voices.sample(
        state.providers.tts, state.providers.tts_voices, voice_id, state.voice_samples
    )
    return Response(
        content=audio.audio,
        media_type=audio.mime_type,
        headers={"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"},
    )
