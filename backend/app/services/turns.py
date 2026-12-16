"""Learner turn submission, retries, conversation context and turn views (M2, M3).

Ordering: one exchange at a time per session. A new learner turn is rejected while the
previous one awaits its reply, so assistant replies always directly follow their turn.

Idempotency (TDD §5.2): a submission is identified by ``client_turn_id`` and the
``Idempotency-Key`` header, fingerprinted with its payload (for voice: the audio's SHA-256).
An identical retry returns the existing turn; any reuse of either identifier with a
different payload is a 409.

Voice pipeline (TDD §5): ``transcribe_turn`` -> ``conversation_reply`` -> ``synthesize_reply``,
each a durable job on the voice lane; ``analyze_reply`` runs on the analysis lane once text
exists and is never awaited by the reply path.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy import delete as sa_delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.audio.normalize import AudioRejected, normalize
from app.db.models import ConversationSession, Profile, ProviderUsageEvent, TranscriptRevision, User
from app.db.models import ReplyChunk as ReplyChunkRow
from app.db.models import Turn as TurnRow
from app.domain.ages import may_involve_minor
from app.domain.scenes import Narration, SceneState
from app.domain.setup import load_setup
from app.jobs.queue import enqueue, requeue
from app.prompts import conversation as conversation_prompt
from app.providers.errors import ProviderError
from app.providers.protocols import AudioStore, ConversationModel
from app.providers.types import ConversationContext, ConversationTurn
from app.schemas.turns import (
    Interruption,
    ModelInfo,
    PartnerNext,
    ReplyChunk,
    TextTurnCreate,
    Turn,
    TurnAudio,
    TurnError,
    TurnEvents,
)
from app.services import grammar_goals
from app.services.errors import DomainError, NotFound

if TYPE_CHECKING:
    from app.domain.personas import Persona

KIND_TRANSCRIBE = "transcribe_turn"
KIND_CONVERSATION_REPLY = "conversation_reply"
KIND_OPEN_CONVERSATION = "open_conversation"
log = logging.getLogger(__name__)
KIND_SYNTHESIZE = "synthesize_reply"
KIND_ANALYZE_REPLY = "analyze_reply"
KIND_PARTNER_CHIME = "partner_chime"
PENDING = ("queued", "processing")
VISIBLE_SESSION_STATES = ("active", "paused", "ended")
NO_SPEECH = "no_speech"

_SERVICE = {
    "asr": "Speech recognition",
    "conversation": "The conversation model",
    "tts": "Speech synthesis",
    None: "The conversation model",  # M2 turns recorded no stage
}
_CODE_TEXT = {
    "unavailable": "{svc} is unavailable. Is its server running?",
    "timeout": "{svc} took too long to respond.",
    "rate_limited": "{svc} is rate limited. Please try again shortly.",
    "quota_exceeded": "{svc} quota is exhausted.",
    "configuration_error": "{svc} is misconfigured (model, voice, URL or key).",
    "invalid_response": "{svc} returned an unusable result.",
    "lease_expired": "Processing was interrupted repeatedly.",
    "internal_error": "An unexpected error occurred.",
    NO_SPEECH: "No speech was recognized. Please record again.",
    "not_generated": "No audio was generated for this reply.",
}


def error_message(code: str, stage: str | None) -> str:
    template = _CODE_TEXT.get(code)
    return template.format(svc=_SERVICE.get(stage, "The service")) if template else code


def dedupe_key(kind: str, turn_id: uuid.UUID, revision_no: int | None = None) -> str:
    return f"{kind}:{turn_id}" if revision_no is None else f"{kind}:{turn_id}:{revision_no}"


class IdempotencyConflict(DomainError):
    code = "idempotency_conflict"
    status_code = 409


class SessionNotActive(DomainError):
    code = "session_not_active"
    status_code = 409


class TurnInProgress(DomainError):
    code = "turn_in_progress"
    status_code = 409


class NotRetryable(DomainError):
    code = "not_retryable"
    status_code = 409


class NotRegenerable(DomainError):
    code = "not_regenerable"
    status_code = 409


class NotInterruptible(DomainError):
    code = "not_interruptible"
    status_code = 409


class AudioNotAvailable(DomainError):
    code = "audio_not_available"
    status_code = 404


class InvalidAudio(DomainError):
    status_code = 422

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _fingerprint(payload: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def fingerprint(body: TextTurnCreate) -> str:
    return _fingerprint({"client_turn_id": str(body.client_turn_id), "input_mode": "text", "text": body.text})


def voice_fingerprint(client_turn_id: uuid.UUID, audio: bytes) -> str:
    return _fingerprint(
        {
            "client_turn_id": str(client_turn_id),
            "input_mode": "voice",
            "audio_sha256": hashlib.sha256(audio).hexdigest(),
        }
    )


async def _owned_session(
    db: AsyncSession, owner: User, session_id: uuid.UUID, *, for_update: bool = False
) -> ConversationSession:
    stmt = select(ConversationSession).where(
        ConversationSession.id == session_id,
        ConversationSession.owner_user_id == owner.id,
        ConversationSession.status.in_(VISIBLE_SESSION_STATES),
    )
    if for_update:
        stmt = stmt.with_for_update()
    session = await db.scalar(stmt)
    if session is None:
        raise NotFound("session not found")
    return session


async def _owned_turn(db: AsyncSession, owner: User, turn_id: uuid.UUID) -> TurnRow:
    turn = await db.scalar(
        select(TurnRow)
        .join(ConversationSession, ConversationSession.id == TurnRow.session_id)
        .where(
            TurnRow.id == turn_id,
            ConversationSession.owner_user_id == owner.id,
            ConversationSession.status.in_(VISIBLE_SESSION_STATES),
        )
    )
    if turn is None:
        raise NotFound("turn not found")
    return turn


async def current_revision(db: AsyncSession, turn: TurnRow) -> TranscriptRevision | None:
    if turn.current_revision_no is None:
        return None
    return await db.scalar(
        select(TranscriptRevision).where(
            TranscriptRevision.turn_id == turn.id, TranscriptRevision.revision_no == turn.current_revision_no
        )
    )


def is_confirmed(revision: TranscriptRevision) -> bool:
    """Typed or edited text is the learner's own; ASR text counts once the learner confirms it."""
    return revision.actor == "learner" or revision.confirmed_at is not None


async def _revision_text(db: AsyncSession, turn: TurnRow) -> str | None:
    revision = await current_revision(db, turn)
    return revision.text if revision else None


async def answered_text(db: AsyncSession, reply: TurnRow) -> str | None:
    """The learner text a reply was written for (ADR 016); None if unknown."""
    if reply.ai_answered_revision_no is None:
        return None
    return await db.scalar(
        select(TranscriptRevision.text).where(
            TranscriptRevision.turn_id == reply.in_reply_to_turn_id,
            TranscriptRevision.revision_no == reply.ai_answered_revision_no,
        )
    )


async def _latest_learner_seq(db: AsyncSession, session_id: uuid.UUID) -> int | None:
    return await db.scalar(
        select(func.max(TurnRow.sequence_no)).where(
            TurnRow.session_id == session_id, TurnRow.speaker == "learner"
        )
    )


def _error(code: str | None, stage: str | None) -> TurnError | None:
    if not code:
        return None
    return TurnError(code=code, message=error_message(code, stage), stage=stage)


def _audio_url(turn: TurnRow) -> str:
    return f"/api/v1/turns/{turn.id}/audio"


def _learner_audio(turn: TurnRow) -> TurnAudio | None:
    if not turn.audio_key:
        return None
    return TurnAudio(
        status="ready",
        url=_audio_url(turn),
        mime_type=turn.audio_mime,
        duration_ms=turn.audio_duration_ms,
        voice=None,
        credit=None,
        model=None,
        error=None,
    )


def _assistant_audio(turn: TurnRow) -> TurnAudio | None:
    if turn.ai_audio_status is None:
        return None
    ready = turn.ai_audio_status == "ready"
    return TurnAudio(
        status=turn.ai_audio_status,
        url=_audio_url(turn) if ready else None,
        mime_type=turn.ai_audio_mime if ready else None,
        duration_ms=None,
        voice=turn.tts_voice_label,
        credit=turn.tts_credit,
        model=ModelInfo(provider=turn.tts_provider, model_id=turn.tts_model_id, prompt_version=None)
        if turn.tts_provider and turn.tts_model_id
        else None,
        error=_error(turn.ai_audio_error_code, "tts"),
    )


def _learner_retryable(turn: TurnRow, latest_learner_seq: int | None, session_active: bool) -> bool:
    return (
        turn.status == "failed"
        and turn.error_code != NO_SPEECH
        and session_active
        and turn.sequence_no == latest_learner_seq
    )


async def to_schema(
    db: AsyncSession, turn: TurnRow, *, latest_learner_seq: int | None = None, session_active: bool = False
) -> Turn:
    learner = turn.speaker == "learner"
    if learner:
        retryable = _learner_retryable(turn, latest_learner_seq, session_active)
    else:
        retryable = turn.ai_audio_status == "failed"
        if turn.status == "failed":  # an opening line (ADR 018)
            retryable = session_active and latest_learner_seq is None
    revision = await current_revision(db, turn) if learner else None
    return Turn(
        id=turn.id,
        session_id=turn.session_id,
        sequence_no=turn.sequence_no,
        speaker=turn.speaker,
        status=turn.status,
        stage=turn.stage if learner and turn.status in PENDING else None,
        input_mode=turn.input_mode,
        text=revision.text if revision else (None if learner else turn.ai_text),
        revision_no=turn.current_revision_no if learner else None,
        original_text=turn.raw_asr_text if learner else None,
        confirmed=is_confirmed(revision) if revision else None,
        in_reply_to_turn_id=turn.in_reply_to_turn_id,
        answered_text=None if learner else await answered_text(db, turn),
        error=_error(turn.error_code, turn.error_stage),
        model=ModelInfo(
            provider=turn.ai_provider, model_id=turn.ai_model_id, prompt_version=turn.ai_prompt_version
        )
        if turn.ai_provider and turn.ai_model_id
        else None,
        asr=ModelInfo(provider=turn.asr_provider, model_id=turn.asr_model_id, prompt_version=None)
        if turn.asr_provider and turn.asr_model_id
        else None,
        audio=_learner_audio(turn) if learner else _assistant_audio(turn),
        interruption=Interruption(heard_chunks=turn.ai_heard_chunks, heard_text=await heard_text(db, turn))
        if not learner and turn.ai_interrupted_at is not None
        else None,
        retryable=retryable,
        by_second=turn.by_second,
        created_at=turn.created_at,
    )


async def _begin_submission(
    db: AsyncSession,
    owner: User,
    session_id: uuid.UUID,
    *,
    client_turn_id: uuid.UUID,
    idempotency_key: str,
    request_fingerprint: str,
) -> tuple[ConversationSession, TurnRow | None]:
    """Lock the session and run the replay/conflict and gating checks.

    Returns ``(session, existing_turn)``; an existing turn means an identical retry.
    """
    session = await _owned_session(db, owner, session_id, for_update=True)  # serializes submissions
    existing = (
        await db.scalars(
            select(TurnRow).where(
                TurnRow.session_id == session.id,
                TurnRow.speaker == "learner",
                or_(TurnRow.client_turn_id == client_turn_id, TurnRow.idempotency_key == idempotency_key),
            )
        )
    ).all()
    if existing:
        match = [
            t
            for t in existing
            if t.client_turn_id == client_turn_id
            and t.idempotency_key == idempotency_key
            and t.request_fingerprint == request_fingerprint
        ]
        await db.commit()
        if match and len(existing) == 1:
            return session, match[0]
        raise IdempotencyConflict(
            "client_turn_id or Idempotency-Key was already used for a different request"
        )

    if session.status != "active":
        await db.commit()
        raise SessionNotActive(f"session is {session.status}; resume it to continue")
    pending = await db.scalar(
        select(func.count())
        .select_from(TurnRow)
        .where(
            TurnRow.session_id == session.id,
            TurnRow.status.in_(PENDING),
            # Also while the partner is still thinking of their opening line.
            or_(TurnRow.speaker == "learner", TurnRow.in_reply_to_turn_id.is_(None)),
        )
    )
    if pending:
        await db.commit()
        raise TurnInProgress("wait for the reply to the previous turn")
    return session, None


async def _next_sequence(db: AsyncSession, session_id: uuid.UUID) -> int:
    last = await db.scalar(select(func.max(TurnRow.sequence_no)).where(TurnRow.session_id == session_id))
    return (last or 0) + 1


async def enqueue_reply_and_analysis(
    db: AsyncSession, turn_id: uuid.UUID, revision_no: int, *, max_attempts: int
) -> None:
    """Queue the reply (voice lane) and the analysis (analysis lane) for a transcript revision."""
    await enqueue(
        db,
        kind=KIND_CONVERSATION_REPLY,
        lane="voice",
        dedupe_key=dedupe_key(KIND_CONVERSATION_REPLY, turn_id),
        payload={"turn_id": str(turn_id)},
        max_attempts=max_attempts,
        priority=10,
    )
    # Analysis is queued independently as soon as text exists; the reply never waits for it.
    await enqueue_analysis(db, turn_id, revision_no, max_attempts=max_attempts)


async def enqueue_analysis(
    db: AsyncSession, turn_id: uuid.UUID, revision_no: int, *, max_attempts: int
) -> None:
    """Queue analysis of one exact transcript revision (deduplicated per revision)."""
    await enqueue(
        db,
        kind=KIND_ANALYZE_REPLY,
        lane="analysis",
        dedupe_key=dedupe_key(KIND_ANALYZE_REPLY, turn_id, revision_no),
        payload={"turn_id": str(turn_id), "revision_no": revision_no},
        max_attempts=max_attempts,
    )


async def request_opening(db: AsyncSession, session: ConversationSession, *, max_attempts: int) -> None:
    """The partner speaks first (ADR 018): their turn, still empty, and the job that writes it.
    Does not commit; creating the session never waits for the model."""
    turn = TurnRow(
        session_id=session.id, speaker="assistant", sequence_no=1, status="queued", ai_audio_status="pending"
    )
    db.add(turn)
    await db.flush()
    await enqueue(
        db,
        kind=KIND_OPEN_CONVERSATION,
        lane="voice",
        dedupe_key=dedupe_key(KIND_OPEN_CONVERSATION, turn.id),
        payload={"turn_id": str(turn.id)},
        max_attempts=max_attempts,
        priority=10,
    )


def is_opening(turn: TurnRow) -> bool:
    """A line of the partner's own, not a reply: the opening (ADR 018), or after a /do (ADR 034)."""
    return turn.speaker == "assistant" and turn.in_reply_to_turn_id is None


def as_speaker(context: ConversationContext, second: bool) -> ConversationContext:
    """The context as the one who speaks sees it (ADR 049): the second partner is ``persona``
    then, and the session's partner ``companion``. Unchanged with one partner."""
    if not second or context.companion is None or context.persona is None:
        return context
    return context.model_copy(
        update={"persona": context.companion, "companion": context.persona, "as_second": True}
    )


def said_to_learner(turn: TurnRow) -> bool:
    """A partner line said to the learner (ADR 049): anything but a partner answering the other."""
    return turn.speaker == "assistant" and turn.reaction_cause != "partner"


def _named(text: str, *who: Persona | None) -> list[bool]:
    return [p is not None and any(n and n in text for n in (p.name, p.reading)) for p in who]


def second_speaks(context: ConversationContext, said: str | None = None) -> bool:
    """Which partner answers (ADR 049): the one the learner named, else whoever spoke last."""
    if context.companion is None or context.persona is None:
        return False
    first, second = _named(
        said if said is not None else context.learner_text, context.persona, context.companion
    )
    if first != second:
        return second
    last = next((t for t in reversed(context.history) if t.speaker == "assistant"), None)
    return last.by_second if last else False


def _acted_by_second(context: ConversationContext) -> bool | None:
    """After a /poke or a partner's response to a /do: whether the second partner did it, by the
    name the line begins with (ADR 048). None if no partner acted."""
    lines = context.scene.narrations if context.scene else ()
    done = next((n for n in reversed(lines) if n.kind == "character"), None)
    if done is None or context.companion is None:
        return None
    return done.text.startswith(context.companion.name)


async def enqueue_chime(
    db: AsyncSession, session: ConversationSession, after: TurnRow, *, exchanges: int, max_attempts: int
) -> None:
    """After a partner's line, give the other partner the chance to answer it (ADR 049), unless
    they have already said ``exchanges`` lines to each other in a row. Does not commit."""
    setup = load_setup(session.setup)
    if exchanges <= 0 or setup is None or not setup.with_friend or session.status != "active":
        return
    causes = (
        await db.scalars(
            select(TurnRow.reaction_cause)
            .where(TurnRow.session_id == session.id, TurnRow.sequence_no <= after.sequence_no)
            .order_by(TurnRow.sequence_no.desc())
            .limit(exchanges)
        )
    ).all()
    if len(causes) >= exchanges and all(c == "partner" for c in causes):
        return
    await enqueue(
        db,
        kind=KIND_PARTNER_CHIME,
        lane="voice",
        dedupe_key=dedupe_key(KIND_PARTNER_CHIME, after.id),
        payload={"turn_id": str(after.id)},
        max_attempts=max_attempts,
        priority=5,
    )


async def react(
    db: AsyncSession,
    session_id: uuid.UUID,
    model: ConversationModel,
    *,
    history_turns: int,
    max_attempts: int,
    poked: bool = False,
    history_chars: int | None = None,
    responded: bool = False,
    adult_content: bool = False,
    chime_after: uuid.UUID | None = None,
    exchanges: int = 0,
    said: str | None = None,
) -> uuid.UUID | None:
    """After the learner's /do (ADR 034), or what the partner did on a /poke (``poked``, ADR 037),
    the partner decides: say something now, or wait for the
    learner. Speaking adds a partner turn of its own (no learner turn before it) and queues its
    speech; waiting adds nothing. Nothing is added if anything else happened meanwhile, or the
    model fails: the learner can always just go on.

    Two partners (ADR 049): the one who acted speaks, else the one ``said`` (the learner's /do)
    names, else whoever spoke last. With ``chime_after``, the other partner may answer that line,
    if it is still the last one; its own speech may still be being made. A new line gives the
    other partner the same chance in turn, up to ``exchanges`` lines in a row."""
    session = await db.get(ConversationSession, session_id)
    if session is None or session.status != "active":
        return None
    busy: ColumnElement[bool] = TurnRow.status.in_(PENDING)
    if chime_after is None:
        busy = or_(busy, TurnRow.ai_audio_status == "pending")
    pending = await db.scalar(
        select(func.count()).select_from(TurnRow).where(TurnRow.session_id == session_id, busy)
    )
    last = await db.scalar(select(func.max(TurnRow.sequence_no)).where(TurnRow.session_id == session_id))
    answered = await db.get(TurnRow, chime_after) if chime_after else None
    if chime_after and (answered is None or answered.speaker != "assistant" or answered.sequence_no != last):
        await db.commit()
        return None
    if pending or last is None:
        await db.commit()
        return None
    probe = TurnRow(session_id=session_id, speaker="assistant", sequence_no=last + 1, reaction=True)
    context = await build_context(
        db,
        session,
        probe,
        history_turns=history_turns,
        history_chars=history_chars,
        adult_content=adult_content,
    )
    if poked or responded:
        context = context.model_copy(update={"poked": poked, "responded": responded})
    if answered is not None:
        second = not answered.by_second
        context = context.model_copy(update={"chime": True, "chime_to_learner": said_to_learner(answered)})
    elif poked or responded:
        acted = _acted_by_second(context)
        second = acted if acted is not None else second_speaks(context, "")
    else:
        second = second_speaks(context, said or "")
    context = as_speaker(context, second)
    if responded and context.scene and context.scene.narrations:
        lines = context.scene.narrations
        did = next((n for n in reversed(lines) if n.kind == "direction"), None)
        done = next((n for n in reversed(lines) if n.kind == "character"), None)
        context = context.model_copy(
            update={
                "learner_did": did.text if did else None,  # the English says "You …"
                "partner_did": (done.en or done.text) if done else None,
            }
        )
    await db.commit()  # nothing held while the model thinks
    try:
        reply = await model.generate(context)
    except ProviderError as exc:
        log.warning("partner reaction failed", extra={"session_id": str(session_id), "error_code": exc.code})
        return None
    text = reply.text.strip()
    if context.companion is not None and context.persona is not None:
        text = conversation_prompt.own_line(text, context.persona.name, context.companion.name)
    if conversation_prompt.waits(text):
        return None
    session = await db.get(ConversationSession, session_id, with_for_update=True, populate_existing=True)
    now_last = await db.scalar(select(func.max(TurnRow.sequence_no)).where(TurnRow.session_id == session_id))
    if session is None or session.status != "active" or now_last != last:
        await db.commit()
        return None
    turn = TurnRow(
        session_id=session_id,
        speaker="assistant",
        sequence_no=last + 1,
        status="completed",
        reaction=True,
        reaction_cause="partner" if answered else "poke" if poked else "response" if responded else "action",
        by_second=second,
        ai_text=text,
        ai_provider=reply.provider,
        ai_model_id=reply.model_id,
        ai_prompt_version=reply.prompt_version,
        ai_audio_status="pending",
    )
    db.add(turn)
    await db.flush()
    await enqueue(
        db,
        kind=KIND_SYNTHESIZE,
        lane="voice",
        dedupe_key=dedupe_key(KIND_SYNTHESIZE, turn.id),
        payload={"turn_id": str(turn.id)},
        max_attempts=max_attempts,
        priority=10,
    )
    await enqueue_chime(db, session, turn, exchanges=exchanges, max_attempts=max_attempts)
    await db.commit()
    return turn.id


async def submit_text_turn(
    db: AsyncSession,
    owner: User,
    session_id: uuid.UUID,
    body: TextTurnCreate,
    *,
    idempotency_key: str,
    max_attempts: int,
) -> tuple[Turn, bool]:
    """Create a typed learner turn and enqueue its reply and analysis. Returns (turn, replayed)."""
    session, existing = await _begin_submission(
        db,
        owner,
        session_id,
        client_turn_id=body.client_turn_id,
        idempotency_key=idempotency_key,
        request_fingerprint=fingerprint(body),
    )
    if existing is not None:
        return await to_schema(db, existing), True

    turn = TurnRow(
        session_id=session.id,
        speaker="learner",
        sequence_no=await _next_sequence(db, session.id),
        status="queued",
        stage="replying",
        input_mode="text",
        client_turn_id=body.client_turn_id,
        idempotency_key=idempotency_key,
        request_fingerprint=fingerprint(body),
        current_revision_no=1,
    )
    db.add(turn)
    await db.flush()
    # Typed text is the learner's own confirmed text: revision 1, actor "learner".
    db.add(
        TranscriptRevision(
            turn_id=turn.id, revision_no=1, text=body.text, actor="learner", confirmed_at=datetime.now(UTC)
        )
    )
    await enqueue_reply_and_analysis(db, turn.id, 1, max_attempts=max_attempts)
    await db.commit()
    await db.refresh(turn)
    return await to_schema(db, turn), False


async def submit_voice_turn(
    db: AsyncSession,
    owner: User,
    session_id: uuid.UUID,
    *,
    client_turn_id: uuid.UUID,
    audio: bytes,
    mime_type: str,
    idempotency_key: str,
    store: AudioStore,
    max_seconds: float,
    min_ms: int,
    max_attempts: int,
) -> tuple[Turn, bool]:
    """Validate and store a recording, create the learner turn and enqueue transcription.

    The original upload is stored unchanged (immutable, FR-114); providers later receive a
    normalized WAV. Returns (turn, replayed).
    """
    fp = voice_fingerprint(client_turn_id, audio)
    session, existing = await _begin_submission(
        db,
        owner,
        session_id,
        client_turn_id=client_turn_id,
        idempotency_key=idempotency_key,
        request_fingerprint=fp,
    )
    if existing is not None:
        return await to_schema(db, existing), True
    await db.commit()  # release the session lock while decoding

    try:
        normalized = await asyncio.to_thread(normalize, audio, max_seconds=max_seconds, min_ms=min_ms)
    except AudioRejected as exc:
        raise InvalidAudio(exc.code, str(exc)) from None

    # Re-check under the lock: another request may have won while we decoded.
    session, existing = await _begin_submission(
        db,
        owner,
        session_id,
        client_turn_id=client_turn_id,
        idempotency_key=idempotency_key,
        request_fingerprint=fp,
    )
    if existing is not None:
        return await to_schema(db, existing), True

    key = await store.put(str(owner.id), str(client_turn_id), audio, mime_type)
    try:
        turn = TurnRow(
            session_id=session.id,
            speaker="learner",
            sequence_no=await _next_sequence(db, session.id),
            status="queued",
            stage="transcribing",
            input_mode="voice",
            client_turn_id=client_turn_id,
            idempotency_key=idempotency_key,
            request_fingerprint=fp,
            audio_key=key,
            audio_mime=mime_type,
            audio_duration_ms=normalized.duration_ms,
        )
        db.add(turn)
        await db.flush()
        await enqueue(
            db,
            kind=KIND_TRANSCRIBE,
            lane="voice",
            dedupe_key=dedupe_key(KIND_TRANSCRIBE, turn.id),
            payload={"turn_id": str(turn.id)},
            max_attempts=max_attempts,
            priority=10,
        )
        await db.commit()
    except BaseException:
        await db.rollback()
        await store.delete(key)  # never leave an orphaned recording
        raise
    await db.refresh(turn)
    return await to_schema(db, turn), False


async def _retry_opening(
    db: AsyncSession, owner: User, session: ConversationSession, turn: TurnRow
) -> TurnEvents:
    """Ask again for an opening line that failed, unless the learner has begun meanwhile."""
    if session.status != "active" or await _latest_learner_seq(db, session.id) is not None:
        await db.commit()
        raise NotRetryable("the conversation has already begun")
    await requeue(db, dedupe_key(KIND_OPEN_CONVERSATION, turn.id))
    turn.status, turn.error_code, turn.error_stage = "queued", None, None
    turn.ai_audio_status = "pending"
    await db.commit()
    return await turn_events(db, owner, turn.id)


async def retry_turn(db: AsyncSession, owner: User, turn_id: uuid.UUID, *, max_attempts: int) -> TurnEvents:
    """Safely retry a failed stage, reusing what already succeeded (stored audio, reply text).

    - failed learner turn (ASR or conversation stage): only the latest learner turn of an
      active session, so a late reply can never land out of order;
    - assistant turn whose audio failed: re-synthesize the same text (no new LLM call).
    Retrying something already queued/processing is a no-op.
    """
    turn = await _owned_turn(db, owner, turn_id)
    session = await _owned_session(db, owner, turn.session_id, for_update=True)
    await db.refresh(turn)

    if turn.speaker == "assistant":
        if is_opening(turn) and turn.status == "failed":
            return await _retry_opening(db, owner, session, turn)
        if turn.ai_audio_status == "failed":
            key = dedupe_key(KIND_SYNTHESIZE, turn.id)
            await enqueue(
                db,
                kind=KIND_SYNTHESIZE,
                lane="voice",
                dedupe_key=key,
                payload={"turn_id": str(turn.id)},
                max_attempts=max_attempts,
                priority=5,
            )
            await requeue(db, key)
            turn.ai_audio_status, turn.ai_audio_error_code = "pending", None
        elif turn.ai_audio_status != "pending":
            await db.commit()
            raise NotRetryable("this reply's audio does not need a retry")
        await db.commit()
        return await turn_events(db, owner, turn.id)

    if turn.status in PENDING:
        await db.commit()
        return await turn_events(db, owner, turn.id)
    if turn.status != "failed" or turn.error_code == NO_SPEECH:
        await db.commit()
        raise NotRetryable(
            "no speech was recognized; record again"
            if turn.error_code == NO_SPEECH
            else "turn has not failed"
        )
    if session.status != "active":
        await db.commit()
        raise SessionNotActive(f"session is {session.status}; resume it to retry")
    if turn.sequence_no != await _latest_learner_seq(db, session.id):
        await db.commit()
        raise NotRetryable("only the most recent turn can be retried")

    kind = KIND_TRANSCRIBE if turn.error_stage == "asr" else KIND_CONVERSATION_REPLY
    key = dedupe_key(kind, turn.id)
    await enqueue(
        db,
        kind=kind,
        lane="voice",
        dedupe_key=key,
        payload={"turn_id": str(turn.id)},
        max_attempts=max_attempts,
        priority=10,
    )
    await requeue(db, key)
    turn.status = "queued"
    turn.stage = "transcribing" if kind == KIND_TRANSCRIBE else "replying"
    turn.error_code = turn.error_stage = None
    await db.commit()
    return await turn_events(db, owner, turn.id)


async def regenerate_reply(
    db: AsyncSession,
    owner: User,
    turn_id: uuid.UUID,
    *,
    expected_revision_no: int,
    store: AudioStore,
    reply_id: uuid.UUID | None = None,
    discard_later: bool = False,
) -> TurnEvents:
    """Replace the partner's reply to a learner turn with a new one (ADR 016, 043, 044).

    Without ``reply_id``: only after a correction, when the turn's text differs from what the
    reply answered (ADR 016). With ``reply_id``: the learner asks for another reply to the same
    words; if that reply is already gone (replaced or deleted), nothing changes, so a repeated
    request cannot replace twice. Only the latest learner turn of an active session, unless
    ``discard_later``: then an earlier turn too, and everything said after it is deleted first, so
    the conversation goes on from there (ADR 044). The old reply is deleted with its chunks,
    audio, what the scene manager recorded after it and the memory of the exchange; the new reply
    is a new turn with a new id.
    """
    found = await _owned_turn(db, owner, turn_id)
    session = await _owned_session(db, owner, found.session_id, for_update=True)
    turn = await db.get(TurnRow, found.id, with_for_update=True, populate_existing=True)
    try:
        if turn is None or turn.speaker != "learner":
            raise NotRegenerable("only the reply to a learner turn can be regenerated")
        if turn.current_revision_no != expected_revision_no:
            from app.services.transcripts import RevisionConflict

            raise RevisionConflict("the transcript was changed; reload it and try again")
        if session.status != "active":
            raise SessionNotActive(f"session is {session.status}; resume it to continue")
        if turn.status in PENDING:
            await db.commit()
            return await turn_events(db, owner, turn.id)
        if turn.sequence_no != await _latest_learner_seq(db, session.id) and not discard_later:
            raise NotRegenerable("only the reply to your most recent turn can be regenerated")
        reply = await db.scalar(select(TurnRow).where(TurnRow.in_reply_to_turn_id == turn.id))
        if reply_id is not None:
            if reply is None or reply.id != reply_id:
                await db.commit()  # already replaced or deleted: nothing to do
                return await turn_events(db, owner, turn.id)
        elif reply is None:
            if not discard_later:
                raise NotRegenerable("this turn has no reply")
        elif await answered_text(db, reply) == await _revision_text(db, turn):
            raise NotRegenerable("the reply already answers this text")
        if reply is not None and (reply.status != "completed" or reply.ai_audio_status == "pending"):
            raise TurnInProgress("wait until the current reply is finished")
        if await _session_busy(db, session.id):
            raise TurnInProgress("wait until the current reply is finished")
        # The finished reply job runs again. It may still be closing, just after the audio.
        if not await requeue(db, dedupe_key(KIND_CONVERSATION_REPLY, turn.id), succeeded=True):
            raise TurnInProgress("wait until the current reply is finished")
        if reply is not None:
            audio_keys = await _discard_reply(db, turn, reply, reembed=False)
        else:
            from app.services import memory

            audio_keys = []
            await memory.forget_turn(db, turn.id)
        if discard_later:
            audio_keys += await _discard_after(db, session.id, turn.sequence_no)
        turn.status, turn.stage = "queued", "replying"
        turn.error_code = turn.error_stage = None
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    for key in audio_keys:
        await store.delete(key)
    return await turn_events(db, owner, turn.id)


async def delete_reply(
    db: AsyncSession,
    owner: User,
    turn_id: uuid.UUID,
    *,
    reply_id: uuid.UUID,
    store: AudioStore,
) -> TurnEvents:
    """Delete the partner's reply to the latest learner turn, leaving the turn unanswered (ADR 043).

    Only the latest learner turn of an active session, and only a finished reply. The reply goes
    with its chunks, audio, what the scene manager recorded after it and the memory of the
    exchange, as when it is regenerated. If ``reply_id`` is no longer the turn's reply (already
    deleted or replaced), nothing changes. The learner may then simply say something else.
    """
    found = await _owned_turn(db, owner, turn_id)
    session = await _owned_session(db, owner, found.session_id, for_update=True)
    turn = await db.get(TurnRow, found.id, with_for_update=True, populate_existing=True)
    try:
        if turn is None or turn.speaker != "learner":
            raise NotRegenerable("only the reply to a learner turn can be deleted")
        if session.status != "active":
            raise SessionNotActive(f"session is {session.status}; resume it to continue")
        if turn.status in PENDING:
            raise TurnInProgress("wait until the current reply is finished")
        reply = await db.scalar(select(TurnRow).where(TurnRow.in_reply_to_turn_id == turn.id))
        if reply is None or reply.id != reply_id:
            await db.commit()  # already deleted or replaced: nothing to do
            return await turn_events(db, owner, turn.id)
        if turn.sequence_no != await _latest_learner_seq(db, session.id):
            raise NotRegenerable("only the reply to your most recent turn can be deleted")
        if reply.status != "completed" or reply.ai_audio_status == "pending":
            raise TurnInProgress("wait until the current reply is finished")
        audio_keys = await _discard_reply(db, turn, reply, reembed=True)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    for key in audio_keys:
        await store.delete(key)
    return await turn_events(db, owner, turn.id)


async def regenerate_reaction(
    db: AsyncSession,
    owner: User,
    turn_id: uuid.UUID,
    model: ConversationModel,
    *,
    store: AudioStore,
    history_turns: int,
    history_chars: int | None,
    max_attempts: int,
    adult_content: bool = False,
    exchanges: int = 0,
) -> tuple[uuid.UUID, uuid.UUID | None]:
    """Replace the partner's latest reaction with a new one, made the same way (ADR 046).

    The old reaction goes first (as ``delete_reaction``), so the partner does not see it while
    deciding again. The partner may again choose to wait; it is asked once more, then None: the
    learner just goes on. A reaction already gone is a 404, so a repeated request does nothing.
    Returns the session and the new reaction, if any.
    """
    found = await _owned_turn(db, owner, turn_id)
    before = await db.scalar(  # a partner's line to the other answers the line before (ADR 049)
        select(TurnRow.id)
        .where(TurnRow.session_id == found.session_id, TurnRow.sequence_no < found.sequence_no)
        .order_by(TurnRow.sequence_no.desc())
        .limit(1)
    )
    session_id, cause = await delete_reaction(db, owner, turn_id, store=store)
    for _ in range(2):
        new = await react(
            db,
            session_id,
            model,
            history_turns=history_turns,
            history_chars=history_chars,
            max_attempts=max_attempts,
            poked=cause == "poke",
            responded=cause == "response",
            adult_content=adult_content,
            chime_after=before if cause == "partner" else None,
            exchanges=exchanges,
        )
        if new is not None:
            return session_id, new
    return session_id, None


async def delete_reaction(
    db: AsyncSession, owner: User, turn_id: uuid.UUID, *, store: AudioStore
) -> tuple[uuid.UUID, str | None]:
    """Delete the partner's latest reaction to a learner action (ADR 035, 045), with its audio.

    Only the session's last turn, in an active session, once its audio is done. A reaction that is
    already gone is a 404, which the client takes as done. Returns its session and what it
    answered (``reaction_cause``; None before migration 0027, taken as a plain action).
    """
    found = await _owned_turn(db, owner, turn_id)
    session = await _owned_session(db, owner, found.session_id, for_update=True)
    turn = await db.get(TurnRow, found.id, with_for_update=True, populate_existing=True)
    try:
        if turn is None or turn.speaker != "assistant" or not turn.reaction:
            raise NotRegenerable("only the partner's reaction to an action can be deleted here")
        if session.status != "active":
            raise SessionNotActive(f"session is {session.status}; resume it to continue")
        last = await db.scalar(select(func.max(TurnRow.sequence_no)).where(TurnRow.session_id == session.id))
        if turn.sequence_no != last:
            raise NotRegenerable("only the latest reaction can be deleted")
        if turn.ai_audio_status == "pending":
            raise TurnInProgress("wait until the reaction is finished")
        chunk_keys = await db.scalars(select(ReplyChunkRow.audio_key).where(ReplyChunkRow.turn_id == turn.id))
        audio_keys = [k for k in (turn.ai_audio_key, *chunk_keys) if k]
        session_id, cause = turn.session_id, turn.reaction_cause
        await db.delete(turn)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    for key in audio_keys:
        await store.delete(key)
    return session_id, cause


async def _session_busy(db: AsyncSession, session_id: uuid.UUID) -> bool:
    """Whether any turn of the session is still being transcribed or answered."""
    pending = await db.scalar(
        select(func.count())
        .select_from(TurnRow)
        .where(TurnRow.session_id == session_id, TurnRow.status.in_(PENDING))
    )
    return bool(pending)


async def _discard_after(db: AsyncSession, session_id: uuid.UUID, sequence_no: int) -> list[str]:
    """Delete every turn said after ``sequence_no`` (does not commit; ADR 044). Returns their audio
    keys, to delete after commit. Revisions, chunks, feedback, scene versions, memory items and
    usage rows cascade in the database; saved study items keep the word and lose the link."""
    later = TurnRow.session_id == session_id, TurnRow.sequence_no > sequence_no
    keys = (await db.execute(select(TurnRow.id, TurnRow.audio_key, TurnRow.ai_audio_key).where(*later))).all()
    ids = [row.id for row in keys]
    if not ids:
        return []
    chunk_keys = await db.scalars(select(ReplyChunkRow.audio_key).where(ReplyChunkRow.turn_id.in_(ids)))
    await db.execute(sa_delete(TurnRow).where(*later).execution_options(synchronize_session=False))
    return [k for row in keys for k in (row.audio_key, row.ai_audio_key) if k] + [k for k in chunk_keys if k]


async def _discard_reply(db: AsyncSession, turn: TurnRow, reply: TurnRow, *, reembed: bool) -> list[str]:
    """Delete a finished reply (does not commit). Returns its audio keys, to delete after commit.

    Its chunks and the scene version recorded after it cascade. The memory of the exchange quoted
    the reply, so it goes too (ADR 041); with ``reembed`` the turn's embedding job runs again now
    (the learner's line alone). Otherwise the next reply queues it (``_after_reply``).
    """
    from app.services import memory

    audio_keys = await _discard_chimes(db, reply)
    chunk_keys = await db.scalars(select(ReplyChunkRow.audio_key).where(ReplyChunkRow.turn_id == reply.id))
    audio_keys += [k for k in (reply.ai_audio_key, *chunk_keys) if k]
    await db.delete(reply)
    await db.flush()  # gone before any later turns are selected
    await memory.forget_turn(db, turn.id)
    if reembed and turn.current_revision_no:
        await requeue(db, memory.embed_dedupe_key(turn.id, turn.current_revision_no), succeeded=True)
    return audio_keys


async def _discard_chimes(db: AsyncSession, line: TurnRow) -> list[str]:
    """Delete the partners' lines to each other right after ``line`` (ADR 049): they answered it.
    Does not commit. Returns their audio keys."""
    later = (
        await db.scalars(
            select(TurnRow)
            .where(TurnRow.session_id == line.session_id, TurnRow.sequence_no > line.sequence_no)
            .order_by(TurnRow.sequence_no)
        )
    ).all()
    keys: list[str] = []
    for t in later:
        if t.reaction_cause != "partner":
            break
        chunk_keys = await db.scalars(select(ReplyChunkRow.audio_key).where(ReplyChunkRow.turn_id == t.id))
        keys += [k for k in (t.ai_audio_key, *chunk_keys) if k]
        await db.delete(t)
    return keys


async def next_partner_line(db: AsyncSession, owner: User, turn_id: uuid.UUID) -> PartnerNext:
    """After a partner's line, or a learner turn's reply: the other partner's answer, if any (ADR 049)."""
    line = await _owned_turn(db, owner, turn_id)
    if line.speaker == "learner":
        reply = await db.scalar(select(TurnRow).where(TurnRow.in_reply_to_turn_id == line.id))
        if reply is None:
            return PartnerNext(state="none")
        line = reply
    after = await db.scalar(
        select(TurnRow)
        .where(TurnRow.session_id == line.session_id, TurnRow.sequence_no > line.sequence_no)
        .order_by(TurnRow.sequence_no)
        .limit(1)
    )
    if after is not None:
        return (
            PartnerNext(state="turn", turn_id=after.id)
            if after.reaction_cause == "partner"
            else PartnerNext(state="none")
        )
    job = await db.scalar(
        text("SELECT state FROM jobs WHERE dedupe_key = :key"),
        {"key": dedupe_key(KIND_PARTNER_CHIME, line.id)},
    )
    if job in ("queued", "running"):
        return PartnerNext(state="thinking", poll_after_ms=500)
    return PartnerNext(state="none")


async def list_turns(db: AsyncSession, owner: User, session_id: uuid.UUID) -> list[Turn]:
    session = await _owned_session(db, owner, session_id)
    rows = (
        await db.scalars(
            select(TurnRow).where(TurnRow.session_id == session.id).order_by(TurnRow.sequence_no)
        )
    ).all()
    latest = max((t.sequence_no for t in rows if t.speaker == "learner"), default=None)
    active = session.status == "active"
    return [await to_schema(db, t, latest_learner_seq=latest, session_active=active) for t in rows]


async def turn_events(db: AsyncSession, owner: User, turn_id: uuid.UUID) -> TurnEvents:
    turn = await _owned_turn(db, owner, turn_id)
    if turn.speaker == "assistant" and turn.in_reply_to_turn_id is not None:
        turn = await _owned_turn(db, owner, turn.in_reply_to_turn_id)
    session = await db.get(ConversationSession, turn.session_id)
    latest = await _latest_learner_seq(db, turn.session_id)
    active = session is not None and session.status == "active"
    reply = (
        turn
        if is_opening(turn)
        else await db.scalar(select(TurnRow).where(TurnRow.in_reply_to_turn_id == turn.id))
    )
    # Done once the learner turn is final and any reply audio has been produced (or failed).
    done = turn.status in ("completed", "failed") and (reply is None or reply.ai_audio_status != "pending")
    return TurnEvents(
        turn=await to_schema(db, turn, latest_learner_seq=latest, session_active=active),
        reply=await to_schema(db, reply, latest_learner_seq=latest, session_active=active) if reply else None,
        chunks=await _spoken_chunks(db, reply) if reply else [],
        done=done,
        poll_after_ms=None if done else 500,
    )


async def _spoken_chunks(db: AsyncSession, reply: TurnRow) -> list[ReplyChunk]:
    rows = await db.scalars(
        select(ReplyChunkRow)
        .where(ReplyChunkRow.turn_id == reply.id, ReplyChunkRow.audio_status != "pending")
        .order_by(ReplyChunkRow.seq)
    )
    return [
        ReplyChunk(
            reply_id=reply.id,
            seq=c.seq,
            text=c.text,
            status="ready" if c.audio_status == "ready" else "failed",
            url=f"/api/v1/turns/{reply.id}/chunks/{c.seq}/audio" if c.audio_status == "ready" else None,
            duration_ms=c.audio_duration_ms,
        )
        for c in rows
    ]


async def heard_text(db: AsyncSession, reply: TurnRow) -> str:
    """What the learner heard of a reply: all of it, or the sentences that had started playing
    when they interrupted (ADR 005 slice 3)."""
    if reply.ai_heard_chunks is None:
        return reply.ai_text or ""
    texts = await db.scalars(
        select(ReplyChunkRow.text)
        .where(ReplyChunkRow.turn_id == reply.id, ReplyChunkRow.seq < reply.ai_heard_chunks)
        .order_by(ReplyChunkRow.seq)
    )
    return "".join(texts)


async def interrupt_reply(
    db: AsyncSession, owner: User, turn_id: uuid.UUID, *, heard_chunks: int | None
) -> TurnEvents:
    """The learner spoke over a reply (barge-in). Records how much was heard (first call wins)
    and completes the learner turn it answered, so the interrupting utterance can be sent at
    once. The reply job notices and stops generating (ADR 005 slice 3)."""
    reply = await _owned_turn(db, owner, turn_id)
    await _owned_session(db, owner, reply.session_id, for_update=True)
    await db.refresh(reply)
    learner_id = reply.in_reply_to_turn_id
    if reply.speaker != "assistant" or (is_opening(reply) and reply.status != "completed"):
        await db.commit()
        raise NotInterruptible("only an AI reply can be interrupted")
    later = await db.scalar(
        select(func.count())
        .select_from(TurnRow)
        .where(TurnRow.session_id == reply.session_id, TurnRow.sequence_no > reply.sequence_no)
    )
    if reply.ai_interrupted_at is None:
        if later:
            await db.commit()
            raise NotInterruptible("only the latest reply can be interrupted")
        reply.ai_interrupted_at = func.now()
        reply.ai_heard_chunks = heard_chunks
        learner = await db.get(TurnRow, learner_id, with_for_update=True) if learner_id else None
        if learner is not None and learner.status in PENDING:
            learner.status, learner.stage = "completed", None
        await db.commit()
        await _record_barge_in(db, reply)
    else:
        await db.commit()
    return await turn_events(db, owner, reply.id)


async def _record_barge_in(db: AsyncSession, reply: TurnRow) -> None:
    """Telemetry: time from the reply's first sentence audio to the interruption."""
    await db.refresh(reply)
    first = await db.scalar(
        select(ReplyChunkRow.updated_at).where(
            ReplyChunkRow.turn_id == reply.id, ReplyChunkRow.seq == 0, ReplyChunkRow.audio_status == "ready"
        )
    )
    if first is None or reply.ai_interrupted_at is None:
        return
    db.add(
        ProviderUsageEvent(
            session_id=reply.session_id,
            turn_id=reply.id,
            stage="turn",
            provider="pipeline",
            model_id="barge_in",
            latency_ms=max(0, int((reply.ai_interrupted_at - first).total_seconds() * 1000)),
            status="ok",
        )
    )
    await db.commit()


async def chunk_audio(db: AsyncSession, owner: User, turn_id: uuid.UUID, seq: int) -> tuple[str, str]:
    """(object key, MIME type) of one spoken sentence of a reply, owner-checked."""
    reply = await _owned_turn(db, owner, turn_id)
    chunk = await db.scalar(
        select(ReplyChunkRow).where(ReplyChunkRow.turn_id == reply.id, ReplyChunkRow.seq == seq)
    )
    if chunk is None or chunk.audio_status != "ready" or not chunk.audio_key or not chunk.audio_mime:
        raise AudioNotAvailable("this sentence has no audio")
    return chunk.audio_key, chunk.audio_mime


async def turn_audio(db: AsyncSession, owner: User, turn_id: uuid.UUID) -> tuple[str, str]:
    """(object key, MIME type) of a turn's audio, owner-checked."""
    turn = await _owned_turn(db, owner, turn_id)
    if turn.speaker == "learner" and turn.audio_key and turn.audio_mime:
        return turn.audio_key, turn.audio_mime
    if (
        turn.speaker == "assistant"
        and turn.ai_audio_status == "ready"
        and turn.ai_audio_key
        and turn.ai_audio_mime
    ):
        return turn.ai_audio_key, turn.ai_audio_mime
    raise AudioNotAvailable("this turn has no audio")


HISTORY_BLOCK = 10  # turns are dropped from the start ten at a time (see ``fit_history``)


def fit_history(
    turns: Sequence[tuple[int, ConversationTurn]], budget_chars: int | None
) -> list[ConversationTurn]:
    """The most recent turns that fit ``budget_chars`` (text and scene lines). When the start has
    to move it moves to a block boundary of the sequence numbers, so the beginning of the prompt
    stays the same for about ten turns and a server's prompt cache can be reused. If even the
    last block is too long, the oldest turns are dropped one by one."""
    size = [len(t.text) + len(t.narration or "") for _, t in turns]
    if budget_chars is None or sum(size) <= budget_chars:
        return [t for _, t in turns]
    for i, (seq, _) in enumerate(turns):
        boundary = i > 0 and seq // HISTORY_BLOCK != turns[i - 1][0] // HISTORY_BLOCK
        if boundary and sum(size[i:]) <= budget_chars:
            return [t for _, t in turns[i:]]
    kept: list[ConversationTurn] = []
    total = 0
    for (_, t), n in zip(reversed(turns), reversed(size), strict=True):
        if total + n > budget_chars:
            break
        kept.append(t)
        total += n
    return kept[::-1]


async def build_context(
    db: AsyncSession,
    session: ConversationSession,
    learner: TurnRow,
    *,
    history_turns: int,
    history_chars: int | None = None,
    adult_content: bool = False,
) -> ConversationContext:
    """Bounded history (at most ``history_turns`` before this turn, and within ``history_chars``,
    see ``fit_history``) plus the current text.

    Failed learner turns are skipped: the partner never answered them. Current learner text
    (latest revision) is used, so later turns see transcript corrections (TDD §5.3).
    """
    rows = (
        await db.scalars(
            select(TurnRow)
            .where(
                TurnRow.session_id == session.id,
                TurnRow.sequence_no < learner.sequence_no,
                or_(
                    TurnRow.speaker == "assistant",
                    and_(TurnRow.speaker == "learner", TurnRow.status == "completed"),
                ),
            )
            .order_by(TurnRow.sequence_no.desc())
            .limit(history_turns)
        )
    ).all()
    from app.services.scenes import latest_state

    scene = await latest_state(db, session.id)
    # A reply may have its own line and a learner's /scene direction (ADR 029): both are told.
    narrated: dict[str, list[Narration]] = {}
    for n in scene.narrations if scene else ():
        narrated.setdefault(n.after_turn_id, []).append(n)
    numbered: list[tuple[int, ConversationTurn]] = []
    for t in reversed(rows):
        if t.speaker == "learner":
            text = await _revision_text(db, t)
        elif t.ai_interrupted_at is not None:
            text = await heard_text(db, t)  # only what the learner heard is history (ADR 005)
        else:
            text = t.ai_text
        lines = narrated.get(str(t.id), [])
        if text:
            numbered.append(
                (
                    t.sequence_no,
                    ConversationTurn(
                        speaker=t.speaker,
                        text=text,
                        interrupted=t.ai_interrupted_at is not None,
                        narration=" ".join(n.text for n in lines) or None,
                        by_partner=bool(lines) and all(n.kind == "character" for n in lines),
                        by_second=t.by_second,
                        to_learner=said_to_learner(t),
                    ),
                )
            )
    history = fit_history(numbered, history_chars)
    # Where history starts, if anything older was left out (ADR 041): by the budget, or by the
    # turn limit (then there may be older turns than those loaded).
    history_from = (
        numbered[len(numbered) - len(history)][0]
        if numbered and (len(history) < len(numbered) or len(rows) >= history_turns > 0)
        else None
    )
    thinks = bool(
        await db.scalar(select(Profile.partner_thinks).where(Profile.user_id == session.owner_user_id))
    )
    if is_opening(learner):
        start = _context(session, scene).model_copy(
            update={
                "grammar_goals": await grammar_goals.hints(db, session),
                "thinking": thinks,
                "adult_content": adult_content,
            }
        )
        if not learner.reaction:
            return start
        # A line of the partner's own after the learner's /do (ADR 034): history, no learner text.
        return start.model_copy(
            update={
                "opening": False,
                "reacting": True,
                "history": tuple(history),
                "history_from": history_from,
                "minor_possible": await _minor_mentioned(db, session.id),
            }
        )
    revision = await db.scalar(
        select(TranscriptRevision).where(
            TranscriptRevision.turn_id == learner.id,
            TranscriptRevision.revision_no == learner.current_revision_no,
        )
    )
    if revision is None:
        raise NotFound("learner turn has no transcript")
    return _context(session, scene).model_copy(
        update={
            "opening": False,
            "history": tuple(history),
            "history_from": history_from,
            "learner_text": revision.text,
            "learner_text_source": "confirmed" if is_confirmed(revision) else "asr",
            "minor_possible": await _minor_mentioned(db, session.id),
            "grammar_goals": await grammar_goals.hints(db, session),
            "thinking": thinks,
            "adult_content": adult_content,
        }
    )


async def _minor_mentioned(db: AsyncSession, session_id: uuid.UUID) -> bool:
    """Looks at the whole session, every transcript revision included: an age that was mentioned
    once must not be forgotten when it leaves the history, or taken back by an edit (ADR 021)."""
    said = await db.scalars(
        select(TranscriptRevision.text)
        .join(TurnRow, TurnRow.id == TranscriptRevision.turn_id)
        .where(TurnRow.session_id == session_id)
    )
    replies = await db.scalars(select(TurnRow.ai_text).where(TurnRow.session_id == session_id))
    return may_involve_minor([*said, *replies])


def _context(session: ConversationSession, scene: SceneState | None) -> ConversationContext:
    """The session's scene and partner before anyone has spoken."""
    from app.domain.personas import companion_for, persona_for

    setup = load_setup(session.setup)
    return ConversationContext(
        scenario=session.scenario,
        target_register=session.register,
        skill_level=session.skill_level,
        learner_text="",
        learner_text_source="confirmed",
        opening=True,
        speaking_style=session.speaking_style,
        scene=scene,
        persona=(persona := persona_for(session.scenario, session.id, setup)),
        setup=setup,
        companion=companion_for(session.id, persona, setup) if setup and setup.with_friend else None,
    )
