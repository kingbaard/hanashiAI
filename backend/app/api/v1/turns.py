from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, File, Form, Header, Path, Query, Request, Response, UploadFile, status
from fastapi.responses import StreamingResponse

from app.api.deps import CurrentUser, DbSession
from app.api.errors import error_responses
from app.audio.normalize import ALLOWED_MIME_TYPES, base_mime_type
from app.audio.store import AudioObjectNotFound
from app.db.models import User
from app.schemas.analysis import TurnAnalysis
from app.schemas.dictionary import TurnTokens
from app.schemas.scenes import SceneActResult
from app.schemas.turns import (
    InterruptRequest,
    PartnerNext,
    RegenerateRequest,
    ReplyTranslation,
    TextTurnCreate,
    Transcript,
    TranscriptUpdate,
    TurnEvents,
    TurnList,
)
from app.services import analysis, scenes, text_annotations, transcripts, translations, turns
from app.services.errors import DomainError, NotFound

router = APIRouter(tags=["turns"])


IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=128)]
_INVALID_AUDIO_OR_VALIDATION: dict[int | str, dict[str, Any]] = {
    422: {
        "description": "Validation error, or audio rejected "
        "(`audio_invalid`, `audio_too_short`, `audio_too_long`)",
        "content": {
            "application/json": {
                "schema": {
                    "oneOf": [
                        {"$ref": "#/components/schemas/HTTPValidationError"},
                        {"$ref": "#/components/schemas/ErrorResponse"},
                    ]
                }
            }
        },
    }
}


_UNKNOWN_REVISION_OR_VALIDATION: dict[int | str, dict[str, Any]] = {
    422: {
        "description": "Validation error, or `unknown_revision` (revert target does not exist)",
        "content": _INVALID_AUDIO_OR_VALIDATION[422]["content"],
    }
}


class TextTurnsDisabled(DomainError):
    code = "text_turns_disabled"
    status_code = 403


class UnsupportedAudioType(DomainError):
    code = "unsupported_media_type"
    status_code = 415


class AudioTooLarge(DomainError):
    code = "audio_too_large"
    status_code = 413


@router.post(
    "/sessions/{session_id}/turns",
    response_model=TurnEvents,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="submitTextTurn",
    responses={
        200: {"model": TurnEvents, "description": "Identical retry: the existing turn"},
        **error_responses(403, 404, 409, 503),
    },
)
async def submit_text_turn(
    session_id: uuid.UUID,
    body: TextTurnCreate,
    request: Request,
    response: Response,
    db: DbSession,
    user: CurrentUser,
    idempotency_key: IdempotencyKey,
) -> TurnEvents:
    """Submit a typed learner turn. The reply is generated asynchronously; poll the turn's events.

    Retries must reuse both ``client_turn_id`` and ``Idempotency-Key``; an identical retry
    returns 200 with the existing turn, a conflicting reuse returns 409.
    """
    settings = request.app.state.settings
    if not settings.enable_text_turns:
        raise TextTurnsDisabled("text turns are disabled")
    turn, replayed = await turns.submit_text_turn(
        db, user, session_id, body, idempotency_key=idempotency_key, max_attempts=settings.job_max_attempts
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
    return await turns.turn_events(db, user, turn.id)


@router.get(
    "/sessions/{session_id}/turns",
    response_model=TurnList,
    operation_id="listTurns",
    responses=error_responses(404, 503),
)
async def list_turns(session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> TurnList:
    """All turns of a session in conversation order."""
    return TurnList(items=await turns.list_turns(db, user, session_id))


@router.get(
    "/turns/{turn_id}/next",
    response_model=PartnerNext,
    operation_id="getNextPartnerLine",
    responses=error_responses(404, 503),
)
async def get_next_partner_line(turn_id: uuid.UUID, db: DbSession, user: CurrentUser) -> PartnerNext:
    """After a partner's line (or the reply to a learner turn): whether the other partner of a group
    scene answers it (ADR 049). Poll while ``thinking``; ``turn`` names their line."""
    return await turns.next_partner_line(db, user, turn_id)


@router.get(
    "/turns/{turn_id}/events",
    response_model=TurnEvents,
    operation_id="getTurnEvents",
    responses=error_responses(404, 503),
)
async def get_turn_events(turn_id: uuid.UUID, db: DbSession, user: CurrentUser) -> TurnEvents:
    """Poll a learner turn until ``done``; ``reply`` holds the AI turn once generated."""
    return await turns.turn_events(db, user, turn_id)


@router.post(
    "/sessions/{session_id}/turns/voice",
    response_model=TurnEvents,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="submitVoiceTurn",
    responses={
        200: {"model": TurnEvents, "description": "Identical retry: the existing turn"},
        **error_responses(403, 404, 409, 411, 413, 415, 503),
        **_INVALID_AUDIO_OR_VALIDATION,
    },
)
async def submit_voice_turn(
    session_id: uuid.UUID,
    request: Request,
    response: Response,
    db: DbSession,
    user: CurrentUser,
    idempotency_key: IdempotencyKey,
    client_turn_id: Annotated[uuid.UUID, Form(description="Stable per turn; reuse it when retrying.")],
    audio: Annotated[
        UploadFile,
        File(
            description=f"Recording; one of {', '.join(sorted(ALLOWED_MIME_TYPES))} "
            "(codec parameters allowed)."
        ),
    ],
) -> TurnEvents:
    """Upload a recorded learner turn (multipart). Transcription, reply and speech run
    asynchronously; poll the turn's events.

    The recording is decoded and checked (size, type, duration) and stored privately and
    unchanged. Retries must reuse ``client_turn_id``, ``Idempotency-Key`` and the same audio.
    """
    settings = request.app.state.settings
    mime_type = base_mime_type(audio.content_type)
    if mime_type is None:
        raise UnsupportedAudioType(
            f"unsupported audio type; use one of {', '.join(sorted(ALLOWED_MIME_TYPES))}"
        )
    data = await audio.read(settings.max_audio_bytes + 1)
    if len(data) > settings.max_audio_bytes:
        raise AudioTooLarge(f"recordings are limited to {settings.max_audio_bytes} bytes")
    turn, replayed = await turns.submit_voice_turn(
        db,
        user,
        session_id,
        client_turn_id=client_turn_id,
        audio=data,
        mime_type=mime_type,
        idempotency_key=idempotency_key,
        store=request.app.state.audio_store,
        max_seconds=settings.max_turn_seconds,
        min_ms=settings.min_turn_ms,
        max_attempts=settings.job_max_attempts,
    )
    if replayed:
        response.status_code = status.HTTP_200_OK
    return await turns.turn_events(db, user, turn.id)


@router.post(
    "/turns/{turn_id}/retry",
    response_model=TurnEvents,
    operation_id="retryTurn",
    responses=error_responses(403, 404, 409, 503),
)
async def retry_turn(turn_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser) -> TurnEvents:
    """Retry the failed stage of a turn, reusing everything that already succeeded.

    Learner turn: re-run transcription or reply generation from the stored recording/text
    (latest turn of an active session only). Assistant turn: re-synthesize its audio from the
    same text. Returns the learner turn's events; poll them as after a submission.
    """
    return await turns.retry_turn(db, user, turn_id, max_attempts=request.app.state.settings.job_max_attempts)


@router.post(
    "/turns/{turn_id}/regenerate",
    response_model=TurnEvents,
    operation_id="regenerateReply",
    responses=error_responses(403, 404, 409, 503),
)
async def regenerate_reply(
    turn_id: uuid.UUID, body: RegenerateRequest, request: Request, db: DbSession, user: CurrentUser
) -> TurnEvents:
    """Replace the AI reply to the latest learner turn with a new one (ADR 016, 043).

    Without ``reply_id``, only when the transcript was corrected since the reply; with it, the
    learner asks for another reply to the same words. Only the latest learner turn of an active
    session, unless ``discard_later``: then an earlier one too, and every turn after it is deleted
    first (ADR 044). The old reply, its audio, the scene changes after it and its memory are deleted and a
    new reply to the current text is generated. Repeating the call (while it is generated, or with
    a ``reply_id`` already replaced) changes nothing. 409 codes: ``not_regenerable`` (not the latest
    turn, or the reply already answers this text), ``revision_conflict``, ``turn_in_progress``,
    ``session_not_active``. Returns the learner turn's events; follow them as after a submission.
    """
    return await turns.regenerate_reply(
        db,
        user,
        turn_id,
        expected_revision_no=body.expected_revision_no,
        store=request.app.state.audio_store,
        reply_id=body.reply_id,
        discard_later=body.discard_later,
    )


@router.delete(
    "/turns/{turn_id}/reply",
    response_model=TurnEvents,
    operation_id="deleteReply",
    responses=error_responses(403, 404, 409),
)
async def delete_reply(
    turn_id: uuid.UUID, reply_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser
) -> TurnEvents:
    """Delete the partner's finished reply to the latest learner turn (ADR 043).

    The reply, its audio, the scene changes after it and its memory are deleted; the learner turn
    stays, unanswered. If ``reply_id`` is no longer the turn's reply, nothing changes (safe to
    repeat). 409 codes: ``not_regenerable`` (not the latest turn), ``turn_in_progress`` (the reply
    is not finished), ``session_not_active``. Returns the learner turn's events.
    """
    return await turns.delete_reply(db, user, turn_id, reply_id=reply_id, store=request.app.state.audio_store)


@router.delete(
    "/turns/{turn_id}",
    status_code=204,
    operation_id="deleteReaction",
    responses=error_responses(403, 404, 409),
)
async def delete_reaction(turn_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser) -> None:
    """Delete the partner's latest reaction to a learner action (ADR 035, 045), with its audio.

    Only reactions (other replies: ``deleteReply``), only the session's last turn, in an active
    session. 409 codes: ``not_regenerable`` (not a reaction, or not the last turn),
    ``turn_in_progress`` (its audio is not done), ``session_not_active``. 404 if already gone."""
    await turns.delete_reaction(db, user, turn_id, store=request.app.state.audio_store)


@router.post(
    "/turns/{turn_id}/reaction/regenerate",
    response_model=SceneActResult,
    operation_id="regenerateReaction",
    responses=error_responses(403, 404, 409),
)
async def regenerate_reaction(
    turn_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser
) -> SceneActResult:
    """Replace the partner's latest reaction with a new one, made the same way (ADR 046): after the
    learner's /do, the partner acting on it, or a /poke. The old one is deleted first; the partner
    may again choose to wait (asked twice), and then ``reaction_turn_id`` is null. Conditions and
    409 codes as for ``deleteReaction``; 404 if already gone. Follow the new reaction as after /do."""
    providers, settings = request.app.state.providers, request.app.state.settings
    session_id, reaction = await turns.regenerate_reaction(
        db,
        user,
        turn_id,
        providers.conversation,
        store=request.app.state.audio_store,
        history_turns=settings.conversation_history_turns,
        history_chars=settings.conversation_history_chars,
        max_attempts=settings.job_max_attempts,
        adult_content=settings.adult_content,
        exchanges=settings.partner_exchanges,
    )
    return SceneActResult(scene=await scenes.session_scene(db, user, session_id), reaction_turn_id=reaction)


@router.post(
    "/turns/{turn_id}/translation",
    response_model=ReplyTranslation,
    operation_id="translateReply",
    responses=error_responses(403, 404, 409, 503),
)
async def translate_reply(
    turn_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser
) -> ReplyTranslation:
    """An English translation of a finished AI reply (ADR 028), made by the analysis model on the
    first request and kept while the reply's text is unchanged. 409 ``not_translatable``: not a
    finished AI reply; 503 ``translation_unavailable``: the model failed, try again."""
    return await translations.translate_reply(db, user, turn_id, request.app.state.providers.analysis)


@router.post(
    "/turns/{turn_id}/interrupt",
    response_model=TurnEvents,
    operation_id="interruptReply",
    responses=error_responses(403, 404, 409),
)
async def interrupt_reply(
    turn_id: uuid.UUID, body: InterruptRequest, db: DbSession, user: CurrentUser
) -> TurnEvents:
    """Barge-in (ADR 005 slice 3): the learner started speaking over this AI reply.

    Records how much of it was heard (only that part is history for the next reply) and
    completes the learner turn it answered, so the interrupting utterance can be sent next. The
    reply stops being generated. Only the latest reply; repeating the call changes nothing.
    Returns the answered learner turn's events.
    """
    return await turns.interrupt_reply(db, user, turn_id, heard_chunks=body.heard_chunks)


@router.get(
    "/turns/{turn_id}/transcript",
    response_model=Transcript,
    operation_id="getTranscript",
    responses=error_responses(404, 409, 503),
)
async def get_transcript(turn_id: uuid.UUID, db: DbSession, user: CurrentUser) -> Transcript:
    """A learner turn's untouched ASR transcript and every revision (FR-020, FR-022).
    409 ``transcript_not_editable`` for assistant turns and turns not yet transcribed."""
    return await transcripts.get_transcript(db, user, turn_id)


@router.patch(
    "/turns/{turn_id}/transcript",
    response_model=Transcript,
    operation_id="updateTranscript",
    responses={**error_responses(403, 404, 409, 503), **_UNKNOWN_REVISION_OR_VALIDATION},
)
async def update_transcript(
    turn_id: uuid.UUID, body: TranscriptUpdate, request: Request, db: DbSession, user: CurrentUser
) -> Transcript:
    """Edit ("I said this"), confirm or revert a learner turn's transcript (FR-021–023, TDD §4.3).

    ``expected_revision_no`` must be the current revision, otherwise 409 ``revision_conflict``
    (reload and reconcile). Edit and revert add a revision and queue analysis of it; earlier
    findings stop being current. Unchanged text only confirms. The original audio, ASR text
    and AI replies never change (the learner may ask for a
    new reply, ``regenerateReply``). 422 ``unknown_revision`` for a revert target that does not exist.
    """
    return await transcripts.update_transcript(
        db, user, turn_id, body, max_attempts=request.app.state.settings.job_max_attempts
    )


@router.get(
    "/turns/{turn_id}/tokens",
    response_model=TurnTokens,
    operation_id="getTurnTokens",
    responses=error_responses(404, 409, 503),
)
async def get_turn_tokens(
    turn_id: uuid.UUID,
    db: DbSession,
    user: CurrentUser,
    revision_no: Annotated[int | None, Query(ge=1)] = None,
) -> TurnTokens:
    """Words, readings and furigana for a learner turn's transcript revision (default: current)
    or an AI reply, with code-point offsets into exactly that text (FR-031, FR-075). ``current``
    is false when the revision has been replaced. 404 ``unknown_revision``; 409
    ``transcript_not_editable`` while there is no text yet."""
    return await text_annotations.turn_tokens(db, user, turn_id, revision_no=revision_no)


@router.get(
    "/turns/{turn_id}/analysis",
    response_model=TurnAnalysis,
    operation_id="getTurnAnalysis",
    responses=error_responses(404),
)
async def get_turn_analysis(turn_id: uuid.UUID, db: DbSession, user: CurrentUser) -> TurnAnalysis:
    """Feedback on a learner turn's current transcript revision (M6; FR-032–034, FR-039, FR-066).

    Poll while ``pending`` or ``stale``. Findings of earlier revisions are never returned;
    ``withheld`` lists points that could not be verified, which are not learner mistakes."""
    return await analysis.turn_analysis(db, user, turn_id)


@router.post(
    "/turns/{turn_id}/analysis/retry",
    response_model=TurnAnalysis,
    operation_id="retryTurnAnalysis",
    responses=error_responses(403, 404, 409),
)
async def retry_turn_analysis(
    turn_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser
) -> TurnAnalysis:
    """Analyse a learner reply again after its feedback failed for good (the analysis model was
    unavailable). Returns ``pending``; poll ``GET /turns/{turn_id}/analysis`` as before. 409
    ``not_retryable`` unless the current revision's analysis failed."""
    return await analysis.retry_analysis(
        db, user, turn_id, max_attempts=request.app.state.settings.job_max_attempts
    )


@router.get(
    "/turns/{turn_id}/audio",
    operation_id="getTurnAudio",
    response_class=Response,
    responses={
        200: {
            "description": "The learner's original recording or the reply's synthesized speech",
            "content": {
                mime: {"schema": {"type": "string", "format": "binary"}}
                for mime in sorted(ALLOWED_MIME_TYPES)
            },
        },
        **error_responses(404, 503),
    },
)
async def get_turn_audio(turn_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser) -> Response:
    """Owner-checked, same-origin audio (no public storage URLs)."""
    key, mime_type = await turns.turn_audio(db, user, turn_id)
    return await _audio_response(request, key, mime_type)


@router.get(
    "/turns/{turn_id}/chunks/{seq}/audio",
    operation_id="getReplyChunkAudio",
    response_class=Response,
    responses={
        200: {
            "description": "Synthesized speech of one sentence of a streamed reply (ADR 005)",
            "content": {
                mime: {"schema": {"type": "string", "format": "binary"}}
                for mime in sorted(ALLOWED_MIME_TYPES)
            },
        },
        **error_responses(404),
    },
)
async def get_reply_chunk_audio(
    turn_id: uuid.UUID,
    seq: Annotated[int, Path(ge=0)],
    request: Request,
    db: DbSession,
    user: CurrentUser,
) -> Response:
    key, mime_type = await turns.chunk_audio(db, user, turn_id, seq)
    return await _audio_response(request, key, mime_type)


@router.get(
    "/turns/{turn_id}/stream",
    operation_id="streamTurnEvents",
    response_class=StreamingResponse,
    responses={
        200: {
            "description": (
                "Server-Sent Events for one learner turn (ADR 005). Events: `turn` (Turn JSON, when "
                "it changes), `reply` (Turn JSON of the reply, text growing while it streams), "
                "`chunk` (ReplyChunk JSON when a sentence's audio is ready; `id: <reply_id>:<seq>`), "
                "`done` (final TurnEvents, then the stream ends), `timeout` (stream ended early: "
                "poll `/events`). Reconnects resume chunks after `Last-Event-ID`. A reply whose id "
                "changes was discarded and regenerated."
            ),
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        },
        **error_responses(404),
    },
)
async def stream_turn_events(
    turn_id: uuid.UUID,
    request: Request,
    db: DbSession,
    user: CurrentUser,
    last_event_id: Annotated[str | None, Header(max_length=100)] = None,
) -> StreamingResponse:
    first = await turns.turn_events(db, user, turn_id)  # owner check; 404 before streaming
    return StreamingResponse(
        _turn_stream(request, user.id, turn_id, first, last_event_id),
        media_type="text/event-stream",
        # no-transform: proxies must not compress (and so buffer) the stream; Next's built-in
        # compression and Caddy's encode honour it.
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


def _sse(event: str, data: str, event_id: str | None = None) -> str:
    head = f"event: {event}\n" + (f"id: {event_id}\n" if event_id else "")
    return f"{head}data: {data}\n\n"


def _resume_point(last_event_id: str | None) -> dict[uuid.UUID, int]:
    try:
        reply_id, seq = (last_event_id or "").rsplit(":", 1)
        return {uuid.UUID(reply_id): int(seq)}
    except ValueError:
        return {}


async def _turn_stream(
    request: Request, owner_id: uuid.UUID, turn_id: uuid.UUID, events: TurnEvents, last_event_id: str | None
) -> AsyncIterator[str]:
    """Re-reads the turn every ``stream_poll_ms`` with a short-lived session and sends changes."""
    settings = request.app.state.settings
    sent_chunks = _resume_point(last_event_id)  # reply id -> highest seq already sent
    sent_turn = sent_reply = ""
    deadline = time.monotonic() + settings.stream_max_seconds
    beat = time.monotonic()
    yield "retry: 1000\n\n"
    while True:
        turn_json = events.turn.model_dump_json()
        if turn_json != sent_turn:
            sent_turn = turn_json
            yield _sse("turn", turn_json)
        if events.reply is not None and (reply_json := events.reply.model_dump_json()) != sent_reply:
            sent_reply = reply_json
            yield _sse("reply", reply_json)
        for chunk in events.chunks:
            if chunk.seq > sent_chunks.get(chunk.reply_id, -1):
                sent_chunks[chunk.reply_id] = chunk.seq
                yield _sse("chunk", chunk.model_dump_json(), f"{chunk.reply_id}:{chunk.seq}")
        if events.done:
            yield _sse("done", events.model_dump_json())
            return
        now = time.monotonic()
        if now > deadline:
            yield _sse("timeout", "{}")
            return
        if now - beat > 15:
            beat = now
            yield ": keep-alive\n\n"
        await asyncio.sleep(settings.stream_poll_ms / 1000)
        if await request.is_disconnected():
            return
        try:
            async with request.app.state.sessionmaker() as db:
                owner = await db.get(User, owner_id)
                if owner is None:
                    return
                events = await turns.turn_events(db, owner, turn_id)
        except NotFound:  # the session was deleted meanwhile
            yield _sse("gone", "{}")
            return


async def _audio_response(request: Request, key: str, mime_type: str) -> Response:
    try:
        data, _ = await request.app.state.audio_store.read(key)
    except AudioObjectNotFound:
        raise turns.AudioNotAvailable("the audio file is missing") from None
    return Response(
        content=data,
        media_type=mime_type,
        headers={
            # Objects are immutable (a new key per write), but the content is private.
            "Cache-Control": "private, max-age=3600",
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
        },
    )
