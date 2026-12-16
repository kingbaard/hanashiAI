"""Job handlers. Each is safe to re-run after a crash or retry (TDD §5.2).

Voice lane:    transcribe_turn -> conversation_reply (streams the reply text and speaks it
               sentence by sentence, ADR 005) [-> synthesize_reply: whole-reply speech on retry]
Analysis lane: analyze_reply (never awaited by the voice lane); summarize_session (after the
               session ends and whenever a reply analysis of an ended session is stored);
               purge_session (session deletion, M8)

Every stage persists its result before queueing the next one in the same transaction,
so a crash or retry resumes at the failed stage without repeating earlier provider calls.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import Awaitable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.analysis.lexical import find_candidates
from app.analysis.verify import apply_citation_check, citation_claims, verify_output
from app.audio.normalize import AudioRejected, normalize
from app.audio.store import AudioObjectNotFound
from app.audio.wav import IncompatibleWav, concat_wav, wav_duration_ms
from app.core.settings import Settings
from app.db.models import (
    AnalysisRun,
    ConversationSession,
    FeedbackItem,
    Profile,
    ReplyChunk,
    SceneStateRow,
    SessionObjectivesRow,
    TranscriptRevision,
    Turn,
)
from app.domain.catalog import SCENARIOS_BY_ID
from app.domain.group import Cast, Voices, parts
from app.domain.happenings import NarrationKind, next_ideas
from app.domain.laughter import spoken_form
from app.domain.objectives import Objective, clean_objectives, template_objectives
from app.domain.personas import companion_for, persona_for
from app.domain.scenes import (
    FEELINGS,
    PartnerFeeling,
    SceneState,
    ToolCall,
    action_tools,
    apply_calls,
    locate_tools,
    move_tools,
    narration_tools,
    starting_calls,
    tool_schemas,
    tracks_moves,
)
from app.domain.setup import about_learner, load_setup
from app.domain.voices import VoiceCasting, friend_voice, usable_voice
from app.jobs.queue import ClaimedJob, enqueue, requeue
from app.prompts import conversation as conversation_prompt
from app.prompts import session_summary as summary_prompt
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.protocols import AudioStore
from app.providers.registry import ProviderSet
from app.providers.style_models import planned_model_id
from app.providers.types import (
    CitationCheckInput,
    ConversationContext,
    ConversationReply,
    FeelingOutput,
    LexicalCandidate,
    ObjectivesInput,
    ProviderUsage,
    ReplyAnalysisInput,
    ReplyAnalysisOutput,
    SceneManagerInput,
    SceneManagerOutput,
    SessionTitleInput,
    SynthesizedAudio,
    VoiceCastingInput,
)
from app.services import deletion, memory, scenes, session_title, story, study, voices
from app.services.session_summary import (
    KIND_SUMMARIZE_SESSION,
    SUMMARY_ROLE,
    build_input,
    enqueue_summary,
    load_snapshot,
    summary_run,
    verified_result,
)
from app.services.transcripts import ANALYSIS_ROLE
from app.services.turns import (
    KIND_ANALYZE_REPLY,
    KIND_CONVERSATION_REPLY,
    KIND_OPEN_CONVERSATION,
    KIND_PARTNER_CHIME,
    KIND_SYNTHESIZE,
    KIND_TRANSCRIBE,
    NO_SPEECH,
    as_speaker,
    build_context,
    dedupe_key,
    enqueue_chime,
    enqueue_reply_and_analysis,
    react,
    second_speaks,
)
from app.services.usage import record_usage
from app.streaming.text import SentenceSplitter

log = logging.getLogger("hanashi.jobs")
# Turns before the analyzed one given to the analyzer as context (TDD §6.1 "nearby turns").
NEARBY_TURNS = 4


@dataclass(frozen=True)
class JobContext:
    settings: Settings
    providers: ProviderSet
    sessionmaker: async_sessionmaker[AsyncSession]
    audio_store: AudioStore


class Handler(Protocol):
    async def run(self, ctx: JobContext, job: ClaimedJob) -> None: ...

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None: ...


def _ms(start: float) -> int:
    return int((time.monotonic() - start) * 1000)


def _voice(ctx: JobContext, session: ConversationSession | None) -> str:
    """The voice to speak with: the one chosen for the session's partner (ADR 019)."""
    return usable_voice(ctx.providers.tts_voices, session.voice if session else None, ctx.providers.tts_voice)


def _cast(ctx: JobContext, session: ConversationSession | None, *, second: bool = False) -> Cast:
    """The voices of a reply: the partner's, and in a group scene the friend's (ADR 027), which is
    matched to the friend and differs from the partner's when the provider offers another. A line
    of the second partner's own (ADR 049) is all in their voice."""
    voice = _voice(ctx, session)
    setup = load_setup(session.setup) if session else None
    if session is None or setup is None or not setup.with_friend:
        return Cast(voice)
    partner = persona_for(session.scenario, session.id, setup)
    friend = companion_for(session.id, partner, setup)
    friends_voice = friend_voice(
        ctx.providers.tts_voices,
        voice,
        session.friend_voice,
        gender=friend.gender,
        age=friend.age,
        seed=friend.seed,
    )
    if second:
        return Cast(friends_voice)
    # Lines that each start with a name are from before ADR 049, when one reply held both.
    return Cast(voice, {partner.name: voice, friend.name: friends_voice})


async def _say(
    ctx: JobContext, text: str, cast: Cast, *, session_id: uuid.UUID, turn_id: uuid.UUID
) -> tuple[SynthesizedAudio, bytes]:
    """A whole reply spoken at once, line by line in each speaker's voice."""
    cfg = ctx.providers.tts_config
    pieces = parts(text, cast) if cast.by_name else [(cast.voice, text)]
    spoken: list[SynthesizedAudio] = []
    for voice, words in pieces or [(cast.voice, text)]:
        audio, _ = await _timed(
            ctx,
            ctx.providers.tts.synthesize(spoken_form(words), voice=voice),
            stage="tts",
            provider=cfg.provider,
            model_id=cfg.model_id,
            session_id=session_id,
            turn_id=turn_id,
        )
        spoken.append(audio)
    if len(spoken) == 1:
        return spoken[0], spoken[0].audio
    return spoken[0], concat_wav([a.audio for a in spoken])


async def _completed_reply(db: AsyncSession, learner_id: uuid.UUID) -> Turn | None:
    """The finished reply to a learner turn. A reply still streaming does not count."""
    return await db.scalar(
        select(Turn).where(Turn.in_reply_to_turn_id == learner_id, Turn.status == "completed")
    )


async def _timed[T](
    ctx: JobContext,
    call: Awaitable[T],
    *,
    stage: str,
    provider: str,
    model_id: str,
    session_id: uuid.UUID,
    turn_id: uuid.UUID | None,
) -> tuple[T, int]:
    """Await a provider call and record usage telemetry for success or a typed failure."""
    start = time.monotonic()
    try:
        result = await call
    except ProviderError as exc:
        await record_usage(
            ctx.sessionmaker,
            stage=stage,
            provider=provider,
            model_id=model_id,
            latency_ms=_ms(start),
            session_id=session_id,
            turn_id=turn_id,
            error_code=exc.code.value,
        )
        raise
    elapsed = _ms(start)
    usage: ProviderUsage | None = getattr(result, "usage", None)
    await record_usage(
        ctx.sessionmaker,
        stage=stage,
        provider=getattr(result, "provider", provider),
        model_id=getattr(result, "model_id", model_id),
        latency_ms=elapsed,
        session_id=session_id,
        turn_id=turn_id,
        usage=usage,
        request_id=getattr(result, "provider_request_id", None),
    )
    return result, elapsed


async def record_queue_wait(ctx: JobContext, job: ClaimedJob) -> None:
    """Queue wait of a voice-lane job, as a telemetry event (stage ``queue``; no content)."""
    async with ctx.sessionmaker() as db:
        turn = await db.get(Turn, uuid.UUID(job.payload["turn_id"]))
        session_id = turn.session_id if turn else None
    await record_usage(
        ctx.sessionmaker,
        stage="queue",
        provider="worker",
        model_id=job.kind,
        latency_ms=job.wait_ms,
        session_id=session_id,
        turn_id=uuid.UUID(job.payload["turn_id"]),
    )


async def _fail_learner(ctx: JobContext, turn_id: uuid.UUID, *, code: str, stage: str) -> None:
    async with ctx.sessionmaker() as db:
        learner = await db.get(Turn, turn_id)
        if learner is not None and await _completed_reply(db, learner.id) is None:
            learner.status, learner.stage = "failed", None
            learner.error_code, learner.error_stage = code, stage
            await db.commit()


class TranscribeTurnHandler:
    """stored recording -> normalized WAV -> ASR -> immutable raw transcript + revision 1."""

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        turn_id = uuid.UUID(job.payload["turn_id"])
        async with ctx.sessionmaker() as db:
            turn = await db.get(Turn, turn_id)
            if turn is None or turn.audio_key is None:
                return  # session deleted meanwhile
            if turn.raw_asr_text is not None:  # resumed after a crash post-commit
                await enqueue_reply_and_analysis(db, turn.id, 1, max_attempts=ctx.settings.job_max_attempts)
                await db.commit()
                return
            turn.status, turn.stage = "processing", "transcribing"
            turn.error_code = turn.error_stage = None
            await db.commit()
            audio_key, session_id = turn.audio_key, turn.session_id

        blob, _ = await ctx.audio_store.read(audio_key)
        try:
            wav = await asyncio.to_thread(
                normalize, blob, max_seconds=ctx.settings.max_turn_seconds + 1, min_ms=0
            )
        except AudioRejected:  # validated at upload; a failure here is not retryable
            await _fail_learner(ctx, turn_id, code="invalid_response", stage="asr")
            return
        cfg = ctx.providers.asr_config
        result, _ = await _timed(
            ctx,
            ctx.providers.asr.transcribe(wav.wav, mime_type="audio/wav", language="ja"),
            stage="asr",
            provider=cfg.provider,
            model_id=cfg.model_id,
            session_id=session_id,
            turn_id=turn_id,
        )
        text = result.text.strip()
        if not text:
            # Not a provider fault: the learner should simply record again.
            await _fail_learner(ctx, turn_id, code=NO_SPEECH, stage="asr")
            return

        async with ctx.sessionmaker() as db:
            turn = await db.get(Turn, turn_id)
            if turn is None:
                return
            if turn.raw_asr_text is None:
                turn.raw_asr_text = text
                turn.current_revision_no = 1
                turn.asr_provider, turn.asr_model_id = result.provider, result.model_id
                turn.stage = "replying"
                # Raw ASR is a machine hypothesis: actor "asr", not confirmed by the learner.
                db.add(TranscriptRevision(turn_id=turn.id, revision_no=1, text=text, actor="asr"))
                await enqueue_reply_and_analysis(db, turn.id, 1, max_attempts=ctx.settings.job_max_attempts)
            try:
                await db.commit()
            except IntegrityError:  # a concurrent run stored the transcript first
                await db.rollback()

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        await _fail_learner(ctx, uuid.UUID(job.payload["turn_id"]), code=error_code, stage="asr")


class _Interrupted(Exception):
    """The learner spoke over the reply (barge-in): stop generating it (ADR 005 slice 3)."""


async def _finish_interrupted_reply(ctx: JobContext, learner_id: uuid.UUID) -> bool:
    """Complete a reply the learner interrupted from the sentences it already has, instead of
    discarding it: the learner heard part of it. Returns True if there was one to finish."""
    async with ctx.sessionmaker() as db:
        reply = await db.scalar(
            select(Turn)
            .where(
                Turn.in_reply_to_turn_id == learner_id,
                Turn.status != "completed",
                Turn.ai_interrupted_at.is_not(None),
            )
            .with_for_update()
        )
        if reply is None:
            return False
        texts = list(
            await db.scalars(
                select(ReplyChunk.text).where(ReplyChunk.turn_id == reply.id).order_by(ReplyChunk.seq)
            )
        )
        reply.status, reply.ai_text = "completed", "".join(texts) or (reply.ai_text or "")
        learner = await db.get(Turn, learner_id)
        if learner is not None and learner.status != "completed":
            learner.status, learner.stage = "completed", None
            learner.error_code = learner.error_stage = None
        if reply.ai_audio_status == "pending":  # speak the (shortened) text as one file
            await enqueue(
                db,
                kind=KIND_SYNTHESIZE,
                lane="voice",
                dedupe_key=dedupe_key(KIND_SYNTHESIZE, reply.id),
                payload={"turn_id": str(reply.id)},
                max_attempts=ctx.settings.job_max_attempts,
                priority=10,
            )
        await _after_reply(ctx, db, reply.session_id, reply.id)
        await db.commit()
        return True


async def _discard_incomplete_reply(ctx: JobContext, learner_id: uuid.UUID) -> None:
    """Delete an assistant turn left mid-stream by a failed or crashed run, with its chunks and
    audio objects. Completed and interrupted replies are never touched."""
    async with ctx.sessionmaker() as db:
        partial = await db.scalar(
            select(Turn).where(
                Turn.in_reply_to_turn_id == learner_id,
                Turn.status != "completed",
                Turn.ai_interrupted_at.is_(None),
            )
        )
        if partial is None:
            return
        keys = [
            k
            for k in await db.scalars(select(ReplyChunk.audio_key).where(ReplyChunk.turn_id == partial.id))
            if k
        ]
        if partial.ai_audio_key:
            keys.append(partial.ai_audio_key)
        await db.delete(partial)  # chunks cascade
        await db.commit()
    for key in keys:
        await ctx.audio_store.delete(key)


async def _store_reply_audio(
    ctx: JobContext, turn_id: uuid.UUID, audio: SynthesizedAudio, data: bytes | None = None
) -> None:
    """Store the complete reply audio once (``data`` overrides ``audio.audio``, e.g. joined
    sentence chunks) and record upload-accepted -> audio-ready."""
    if audio.mime_type not in ("audio/wav", "audio/webm", "audio/ogg", "audio/mp4"):
        raise ProviderError(
            ProviderErrorCode.INVALID_RESPONSE,
            role="tts",
            provider=audio.provider,
            message="unsupported audio type",
        )
    key = await ctx.audio_store.put("", str(turn_id), audio.audio if data is None else data, audio.mime_type)
    stored = False
    try:
        async with ctx.sessionmaker() as db:
            turn = await db.get(Turn, turn_id, with_for_update=True)
            if turn is None or turn.ai_audio_status == "ready":
                return
            turn.ai_audio_key, turn.ai_audio_mime = key, audio.mime_type
            turn.ai_audio_status, turn.ai_audio_error_code = "ready", None
            turn.tts_provider, turn.tts_model_id = audio.provider, audio.model_id
            turn.tts_voice, turn.tts_voice_label, turn.tts_credit = (
                audio.voice,
                audio.voice_label,
                audio.credit,
            )
            learner = await db.get(Turn, turn.in_reply_to_turn_id) if turn.in_reply_to_turn_id else None
            await db.commit()
            stored = True
            if learner is not None:
                # Server-side time from upload accepted to the complete reply audio. Excludes
                # recording, upload transfer and browser playback (measured in the browser).
                await db.refresh(turn)
                await record_usage(
                    ctx.sessionmaker,
                    stage="turn",
                    provider="pipeline",
                    model_id="accepted_to_audio_ready",
                    latency_ms=int((turn.updated_at - learner.created_at).total_seconds() * 1000),
                    session_id=turn.session_id,
                    turn_id=learner.id,
                )
    finally:
        if not stored:
            await ctx.audio_store.delete(key)  # lost the race or failed: no orphaned object


async def _mark_audio_failed(ctx: JobContext, turn_id: uuid.UUID, code: str) -> None:
    async with ctx.sessionmaker() as db:
        turn = await db.get(Turn, turn_id)
        if turn is not None and turn.ai_audio_status == "pending":
            turn.ai_audio_status, turn.ai_audio_error_code = "failed", code
            await db.commit()


async def _after_reply(ctx: JobContext, db: AsyncSession, session_id: uuid.UUID, reply_id: uuid.UUID) -> None:
    """Background work for a just-completed AI reply (does not commit; only queues, never on the
    reply path): the session's first title, and the scene manager (ADR 009)."""
    session = await db.get(ConversationSession, session_id)
    if session is None:
        return
    await session_title.after_reply(db, session, max_attempts=ctx.settings.job_max_attempts)
    if session.status == "active":
        await scenes.enqueue_manage(db, session_id, reply_id, max_attempts=2)
    reply = await db.get(Turn, reply_id)
    learner = await db.get(Turn, reply.in_reply_to_turn_id) if reply and reply.in_reply_to_turn_id else None
    if ctx.providers.embedding is not None and learner and learner.current_revision_no:  # memory (ADR 041)
        # A regenerated reply (ADR 016, 043) finds the revision's job already finished: run it again,
        # so the exchange quotes the new reply.
        key = memory.embed_dedupe_key(learner.id, learner.current_revision_no)
        if not await requeue(db, key, succeeded=True):
            await memory.enqueue_embed(
                db, learner.id, learner.current_revision_no, max_attempts=ctx.settings.job_max_attempts
            )


async def _with_memory(
    ctx: JobContext, session_id: uuid.UUID, context: ConversationContext
) -> ConversationContext:
    """Recalled lines for this reply (ADR 041), after the reply row is committed so nothing is
    held while the query is embedded. Bounded; on any failure the reply goes ahead without."""
    if ctx.providers.embedding is None:
        return context
    async with ctx.sessionmaker() as db:
        session = await db.get(ConversationSession, session_id)
        if session is None:
            return context
        found = await memory.recall(db, ctx.providers.embedding, ctx.settings, session, context)
    if found.searched:
        log.info(
            "memory recalled",
            extra={
                "session_id": str(session_id),
                "searched": found.searched,
                "recalled": len(found.recalled),
                "remembered": len(found.remembered),
                "recall_ms": found.ms,
            },
        )
    if not (found.recalled or found.remembered):
        return context
    return context.model_copy(update={"recalled": found.recalled, "remembered": found.remembered})


class EmbedMemoryHandler:
    """Embeds a learner turn for the partner's memory (ADR 041, analysis lane). Does nothing when
    memory is off, the turn is gone, or it has been edited since (its own job follows)."""

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        if ctx.providers.embedding is None:
            return
        await memory.index_turn(
            ctx.sessionmaker,
            ctx.providers.embedding,
            uuid.UUID(job.payload["turn_id"]),
            int(job.payload["revision_no"]),
        )

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        log.warning(
            "memory not stored", extra={"turn_id": job.payload.get("turn_id"), "error_code": error_code}
        )


class ConversationReplyHandler:
    """learner text -> streamed conversation model -> sentences -> TTS per sentence (ADR 005).

    The assistant turn is created when streaming starts (``processing``) and each sentence is
    persisted as it completes, text first and then its audio, so the browser can play the first
    sentence while the model is still writing. The turn becomes immutable (``completed``) when
    its text is complete. Never calls analysis.
    """

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        learner_id = uuid.UUID(job.payload["turn_id"])
        async with ctx.sessionmaker() as db:
            learner = await db.get(Turn, learner_id)
            if learner is None:
                return  # session deleted meanwhile
            done = await _completed_reply(db, learner_id)
            if done is not None:  # resumed after a crash once the text was complete
                learner.status, learner.stage = "completed", None
                if done.ai_audio_status == "pending":  # finish the audio from the full text
                    await enqueue(
                        db,
                        kind=KIND_SYNTHESIZE,
                        lane="voice",
                        dedupe_key=dedupe_key(KIND_SYNTHESIZE, done.id),
                        payload={"turn_id": str(done.id)},
                        max_attempts=ctx.settings.job_max_attempts,
                        priority=10,
                    )
                await db.commit()
                return
        if await _finish_interrupted_reply(ctx, learner_id):  # re-run after a barge-in
            return
        await _discard_incomplete_reply(ctx, learner_id)

        async with ctx.sessionmaker() as db:
            learner = await db.get(Turn, learner_id)
            session = await db.get(ConversationSession, learner.session_id) if learner else None
            if learner is None or session is None:
                return
            learner.status, learner.stage = "processing", "replying"
            learner.error_code = learner.error_stage = None
            context = await build_context(
                db,
                session,
                learner,
                history_turns=ctx.settings.conversation_history_turns,
                history_chars=ctx.settings.conversation_history_chars,
                adult_content=ctx.settings.adult_content,
            )
            # Two partners (ADR 049): the one the learner named answers, else whoever spoke last.
            second = second_speaks(context)
            context = as_speaker(context, second)
            # Lock the session so sequence numbers are assigned one at a time.
            await db.execute(
                select(ConversationSession.id).where(ConversationSession.id == session.id).with_for_update()
            )
            last = await db.scalar(select(func.max(Turn.sequence_no)).where(Turn.session_id == session.id))
            cfg = ctx.providers.conversation_config
            assistant = Turn(
                session_id=session.id,
                speaker="assistant",
                sequence_no=(last or 0) + 1,
                status="processing",
                in_reply_to_turn_id=learner_id,
                by_second=second,
                ai_answered_revision_no=learner.current_revision_no,
                ai_provider=cfg.provider,
                ai_model_id=planned_model_id(
                    ctx.settings, style=session.speaking_style, level=session.skill_level
                ),
                ai_audio_status="pending",
            )
            db.add(assistant)
            try:
                await db.commit()
            except IntegrityError:  # a concurrent run created the reply first
                await db.rollback()
                return
            reply_id, session_id, accepted_at = assistant.id, session.id, learner.created_at
            cast = _cast(ctx, session, second=second)

        context = await _with_memory(ctx, session_id, context)
        stream = _ReplyStream(
            ctx, reply_id=reply_id, session_id=session_id, accepted_at=accepted_at, cast=cast
        )
        try:
            reply = await stream.run(context, learner_id)
        except BaseException:
            # The learner may have interrupted just before the model failed: keep what they heard.
            if not await _finish_interrupted_reply(ctx, learner_id):
                await _discard_incomplete_reply(ctx, learner_id)
                raise
            return

        if reply is None:  # interrupted: complete it with the sentences produced so far
            async with ctx.sessionmaker() as db:
                reply_row = await db.get(Turn, reply_id)
                if reply_row is None:
                    return
                reply_row.status, reply_row.ai_text = "completed", stream.spoken_text
                await _after_reply(ctx, db, session_id, reply_id)
                await db.commit()
            await stream.finish_audio(stream.spoken_text)
            return

        text = reply.text
        if context.companion is not None and context.persona is not None:
            text = conversation_prompt.own_line(text, context.persona.name, context.companion.name) or text
        async with ctx.sessionmaker() as db:
            reply_row = await db.get(Turn, reply_id)
            learner = await db.get(Turn, learner_id)
            session = await db.get(ConversationSession, session_id)
            if reply_row is None or learner is None or session is None:
                return
            reply_row.status, reply_row.ai_text = "completed", text
            reply_row.ai_provider, reply_row.ai_model_id = reply.provider, reply.model_id
            reply_row.ai_prompt_version = reply.prompt_version
            learner.status, learner.stage = "completed", None
            learner.error_code = learner.error_stage = None
            await _after_reply(ctx, db, session_id, reply_id)
            # The other partner may answer it (ADR 049); never on the reply path.
            await enqueue_chime(
                db,
                session,
                reply_row,
                exchanges=ctx.settings.partner_exchanges,
                max_attempts=ctx.settings.job_max_attempts,
            )
            await db.commit()

        await stream.finish_audio(text)

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        learner_id = uuid.UUID(job.payload["turn_id"])
        if await _finish_interrupted_reply(ctx, learner_id):
            return
        await _discard_incomplete_reply(ctx, learner_id)
        await _fail_learner(ctx, learner_id, code=error_code, stage="conversation")


class PartnerChimeHandler:
    """Two partners (ADR 049): after one partner's line, the other may answer it, or let it pass.
    Nothing happens if anything was said or done since (``react`` checks). The line is written
    whole and spoken by the usual speech job; it may give the first partner the same chance."""

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        after_id = uuid.UUID(job.payload["turn_id"])
        async with ctx.sessionmaker() as db:
            after = await db.get(Turn, after_id)
            if after is None or after.speaker != "assistant":
                return
            await react(
                db,
                after.session_id,
                ctx.providers.conversation,
                history_turns=ctx.settings.conversation_history_turns,
                history_chars=ctx.settings.conversation_history_chars,
                max_attempts=ctx.settings.job_max_attempts,
                adult_content=ctx.settings.adult_content,
                chime_after=after_id,
                exchanges=ctx.settings.partner_exchanges,
            )

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        log.warning(
            "partner chime failed", extra={"turn_id": job.payload.get("turn_id"), "error_code": error_code}
        )


class OpenConversationHandler:
    """The partner's first line, before the learner has said anything (ADR 018).

    One short line, so it is written whole and then spoken by the usual speech job. A re-run
    finds the finished line and does nothing. If it fails the learner can retry or just begin.
    """

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        turn_id = uuid.UUID(job.payload["turn_id"])
        async with ctx.sessionmaker() as db:
            turn = await db.get(Turn, turn_id)
            session = await db.get(ConversationSession, turn.session_id) if turn else None
            if turn is None or session is None or turn.status == "completed":
                return
            turn.status = "processing"
            context = await build_context(
                db, session, turn, history_turns=0, adult_content=ctx.settings.adult_content
            )
            session_id = session.id
            await db.commit()

        cfg = ctx.providers.conversation_config
        reply, _ = await _timed(
            ctx,
            ctx.providers.conversation.generate(context),
            stage="conversation",
            provider=cfg.provider,
            model_id=cfg.model_id,
            session_id=session_id,
            turn_id=turn_id,
        )
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id, with_for_update=True)
            turn = await db.get(Turn, turn_id, with_for_update=True)
            if session is None or turn is None or turn.status == "completed":
                return
            turn.status, turn.ai_text = "completed", reply.text
            turn.ai_provider, turn.ai_model_id = reply.provider, reply.model_id
            turn.ai_prompt_version = reply.prompt_version
            # Spoken once the learner has also confirmed the partner's voice (ADR 019).
            await voices.speak_opening(db, session, max_attempts=ctx.settings.job_max_attempts)
            # With two partners the other may say hello too (ADR 049).
            await enqueue_chime(
                db,
                session,
                turn,
                exchanges=ctx.settings.partner_exchanges,
                max_attempts=ctx.settings.job_max_attempts,
            )
            await db.commit()

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        async with ctx.sessionmaker() as db:
            turn = await db.get(Turn, uuid.UUID(job.payload["turn_id"]))
            if turn is not None and turn.status != "completed":
                turn.status, turn.error_code, turn.error_stage = "failed", error_code, "conversation"
                turn.ai_audio_status = None
                await db.commit()


class _ReplyStream:
    """One streamed reply: LLM deltas -> sentences -> (text row, then audio) per sentence."""

    def __init__(
        self,
        ctx: JobContext,
        *,
        reply_id: uuid.UUID,
        session_id: uuid.UUID,
        accepted_at: datetime,
        cast: Cast,
    ) -> None:
        self.ctx = ctx
        self.reply_id = reply_id
        self.session_id = session_id
        self.accepted_at = accepted_at
        self.cast = cast
        self.voices = Voices(cast)  # who speaks each sentence, in order
        self.visible = ""  # reply text so far (what the learner sees)
        self.sentences: asyncio.Queue[tuple[int, str] | None] = asyncio.Queue()
        self.audio: list[SynthesizedAudio] = []
        self.speech_error: str | None = None
        self.next_seq = 0
        self.started = time.monotonic()
        self.speaker: asyncio.Task[None] | None = None
        self.aborted = False
        self.texts: list[str] = []  # stored sentences, in order

    @property
    def spoken_text(self) -> str:
        return "".join(self.texts)

    async def run(self, context: ConversationContext, learner_id: uuid.UUID) -> ConversationReply | None:
        """The model's reply, or None if the learner interrupted it (sentences stored so far
        are still spoken; ``spoken_text`` is the reply's text then)."""
        splitter = SentenceSplitter()

        async def on_delta(delta: str) -> None:
            self.visible += delta
            for sentence in splitter.feed(delta):
                await self._add_sentence(sentence)

        self.speaker = asyncio.create_task(self._speak())
        try:
            cfg = self.ctx.providers.conversation_config
            reply, _ = await _timed(
                self.ctx,
                self.ctx.providers.conversation.stream(context, on_delta),
                stage="conversation",
                provider=cfg.provider,
                model_id=cfg.model_id,
                session_id=self.session_id,
                turn_id=learner_id,
            )
            for sentence in splitter.flush():
                await self._add_sentence(sentence)
        except _Interrupted:
            await self.sentences.put(None)  # finish speaking what is stored, then stop
            return None
        except BaseException:
            # Stop after the sentence in progress, not mid-write: a cancelled audio write could
            # leave an object no chunk row points to. Bounded by the TTS timeout.
            self.aborted = True
            await self.sentences.put(None)
            with contextlib.suppress(Exception):
                await asyncio.shield(self.speaker)
            raise
        await self.sentences.put(None)
        return reply

    async def _add_sentence(self, sentence: str) -> None:
        seq = self.next_seq
        self.next_seq += 1
        if seq == 0:
            await record_usage(
                self.ctx.sessionmaker,
                stage="turn",
                provider="pipeline",
                model_id="llm_first_sentence",
                latency_ms=_ms(self.started),
                session_id=self.session_id,
                turn_id=self.reply_id,
            )
        async with self.ctx.sessionmaker() as db:
            assistant = await db.get(Turn, self.reply_id)
            if assistant is not None and assistant.ai_interrupted_at is not None:
                raise _Interrupted  # this sentence would never be heard: stop here
            db.add(ReplyChunk(turn_id=self.reply_id, seq=seq, text=sentence, audio_status="pending"))
            if assistant is not None:
                assistant.ai_text = self.visible.strip()
            await db.commit()
        self.texts.append(sentence)
        await self.sentences.put((seq, sentence))

    async def _speak(self) -> None:
        """Synthesizes sentences in order while the model keeps writing."""
        cfg = self.ctx.providers.tts_config
        while (item := await self.sentences.get()) is not None and not self.aborted:
            seq, sentence = item
            voice, words = self.voices.next(sentence)
            if self.speech_error is not None:
                await self._set_chunk(seq, status="failed")
                continue
            try:
                audio, _ = await _timed(
                    self.ctx,
                    self.ctx.providers.tts.synthesize(spoken_form(words), voice=voice),
                    stage="tts",
                    provider=cfg.provider,
                    model_id=cfg.model_id,
                    session_id=self.session_id,
                    turn_id=self.reply_id,
                )
            except ProviderError as exc:
                # The text still completes; the learner can retry speech for the whole reply.
                self.speech_error = exc.code.value
                await self._set_chunk(seq, status="failed")
                continue
            key = await self.ctx.audio_store.put("", str(self.reply_id), audio.audio, audio.mime_type)
            if not await self._set_chunk(seq, status="ready", key=key, audio=audio):
                await self.ctx.audio_store.delete(key)
                continue
            self.audio.append(audio)
            if seq == 0:
                await self._record_first_audio()

    async def _set_chunk(
        self, seq: int, *, status: str, key: str | None = None, audio: SynthesizedAudio | None = None
    ) -> bool:
        async with self.ctx.sessionmaker() as db:
            chunk = await db.scalar(
                select(ReplyChunk).where(ReplyChunk.turn_id == self.reply_id, ReplyChunk.seq == seq)
            )
            if chunk is None:  # the reply was discarded meanwhile
                return False
            chunk.audio_status, chunk.audio_key = status, key
            if audio is not None:
                chunk.audio_mime = audio.mime_type
                chunk.audio_duration_ms = wav_duration_ms(audio.audio)
            await db.commit()
            return True

    async def _record_first_audio(self) -> None:
        async with self.ctx.sessionmaker() as db:
            now = await db.scalar(select(func.now()))
        if now is not None:
            await record_usage(
                self.ctx.sessionmaker,
                stage="turn",
                provider="pipeline",
                model_id="accepted_to_first_audio",
                latency_ms=int((now - self.accepted_at).total_seconds() * 1000),
                session_id=self.session_id,
                turn_id=self.reply_id,
            )

    async def finish_audio(self, full_text: str) -> None:
        """Waits for the last sentence, then stores the reply's single audio file."""
        if self.speaker is not None:
            await self.speaker
        if self.speech_error is not None:
            await _mark_audio_failed(self.ctx, self.reply_id, self.speech_error)
            return
        audio: SynthesizedAudio | None = self.audio[0] if self.audio else None
        joined: bytes | None = None
        complete = len(self.audio) == len(self.texts)  # every stored sentence was spoken
        if complete and audio is not None and all(a.mime_type == "audio/wav" for a in self.audio):
            with contextlib.suppress(IncompatibleWav):
                joined = concat_wav([a.audio for a in self.audio])
        if audio is None or joined is None:
            # Not joinable (or nothing was spoken): synthesize the full text once instead.
            try:
                audio, joined = await _say(
                    self.ctx, full_text, self.cast, session_id=self.session_id, turn_id=self.reply_id
                )
            except (ProviderError, IncompatibleWav) as exc:
                code = exc.code.value if isinstance(exc, ProviderError) else "invalid_response"
                await _mark_audio_failed(self.ctx, self.reply_id, code)
                return
        await _store_reply_audio(self.ctx, self.reply_id, audio, joined)


class SynthesizeReplyHandler:
    """assistant text -> TTS -> private audio object. Audio always belongs to exactly ``ai_text``
    (laughter marks are laughed, not read: ``app.domain.laughter``)."""

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        turn_id = uuid.UUID(job.payload["turn_id"])
        async with ctx.sessionmaker() as db:
            turn = await db.get(Turn, turn_id)
            if turn is None or turn.ai_text is None or turn.ai_audio_status == "ready":
                return
            text, session_id = turn.ai_text, turn.session_id
            cast = _cast(ctx, await db.get(ConversationSession, session_id), second=turn.by_second)

        audio, joined = await _say(ctx, text, cast, session_id=session_id, turn_id=turn_id)
        await _store_reply_audio(ctx, turn_id, audio, joined)

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        async with ctx.sessionmaker() as db:
            turn = await db.get(Turn, uuid.UUID(job.payload["turn_id"]))
            if turn is not None and turn.ai_audio_status != "ready":
                turn.ai_audio_status, turn.ai_audio_error_code = "failed", error_code
                await db.commit()


class AnalyzeReplyHandler:
    """Analyzes one exact transcript revision and stores the run (M4, M6; TDD §4.3, §6).

    Before the call, katakana/Latin words are looked up in the dictionary (lexical candidates);
    after it, the output is verified against the text and those lookups
    (``app.analysis.verify``) and stored as a run plus one ``feedback_items`` row per item.

    The revision is checked twice: before calling the analyzer (a revision already replaced is
    not analyzed at all) and again, under the turn's row lock, when the result is written. A
    result whose revision was replaced meanwhile is recorded as ``superseded`` without its
    result, so it can never become current. One run per (turn, revision): a re-run after a
    crash finds the stored run and does nothing. Nothing here touches the reply path: the
    conversation never waits for analysis (FR-113).
    """

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        turn_id = uuid.UUID(job.payload["turn_id"])
        revision_no = int(job.payload["revision_no"])
        cfg = ctx.providers.analysis_config
        async with ctx.sessionmaker() as db:
            turn = await db.get(Turn, turn_id)
            if turn is None:
                return
            session = await db.get(ConversationSession, turn.session_id)
            revision = await db.scalar(
                select(TranscriptRevision).where(
                    TranscriptRevision.turn_id == turn_id, TranscriptRevision.revision_no == revision_no
                )
            )
            if session is None or revision is None:
                return
            session_id = session.id
            explanation_language = (
                await db.scalar(
                    select(Profile.explanation_language).where(Profile.user_id == session.owner_user_id)
                )
                or "en"
            )
            if await _analysis_run_exists(db, turn_id, revision_no):
                return
            if turn.current_revision_no != revision_no:
                await _store_run(
                    db,
                    turn,
                    revision_no,
                    state="superseded",
                    provider=cfg.provider,
                    model_id=cfg.model_id,
                    max_attempts=ctx.settings.job_max_attempts,
                )
                return
            nearby = (await build_context(db, session, turn, history_turns=NEARBY_TURNS)).history
            text, scenario, register = revision.text, session.scenario, session.register
            style = session.speaking_style
            setup = load_setup(session.setup)

        dictionary = ctx.providers.dictionary
        candidates = await asyncio.to_thread(find_candidates, text, dictionary)
        dictionary_version = dictionary.get_version().dataset_version
        analysis_input = ReplyAnalysisInput(
            turn_id=str(turn_id),
            revision_no=revision_no,
            text=text,
            scenario=scenario,
            target_register=register,
            nearby_turns=nearby,
            lexical_candidates=candidates,
            dictionary_version=dictionary_version,
            explanation_language="ja" if explanation_language == "ja" else "en",
            speaking_style=style,
            situation=setup.situation if setup else None,
            learner=about_learner(setup),
        )

        output, _ = await _timed(
            ctx,
            ctx.providers.analysis.analyze_reply(analysis_input),
            stage="analysis",
            provider=cfg.provider,
            model_id=cfg.model_id,
            session_id=session_id,
            turn_id=turn_id,
        )
        # The partner's turn just before the reply, as heard (ADR 008: responsiveness).
        partner_turn = nearby[-1].text if nearby and nearby[-1].speaker == "assistant" else None
        output = verify_output(output, text, candidates, dictionary_version, partner_turn)
        output = await _check_citations(
            ctx, output, candidates, cfg, session_id, turn_id, explanation_language
        )

        async with ctx.sessionmaker() as db:
            turn = await db.get(Turn, turn_id, with_for_update=True)  # serializes with edits
            if turn is None or await _analysis_run_exists(db, turn_id, revision_no):
                await db.commit()
                return
            current = turn.current_revision_no == revision_no
            await _store_run(
                db,
                turn,
                revision_no,
                state="completed" if current else "superseded",
                provider=output.provider,
                model_id=output.model_id,
                prompt_version=output.prompt_version,
                schema_version=output.schema_version,
                result=_assessments(output) if current else None,
                dictionary_version=dictionary_version,
                items=output if current else None,
                max_attempts=ctx.settings.job_max_attempts,
            )
        log.info(
            "analysis stored" if current else "analysis superseded by a newer revision",
            extra={"job_id": str(job.id)},
        )

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        log.warning("analysis failed permanently", extra={"job_id": str(job.id), "error_code": error_code})
        turn_id = uuid.UUID(job.payload["turn_id"])
        revision_no = int(job.payload["revision_no"])
        cfg = ctx.providers.analysis_config
        async with ctx.sessionmaker() as db:
            turn = await db.get(Turn, turn_id, with_for_update=True)
            if turn is None or await _analysis_run_exists(db, turn_id, revision_no):
                await db.commit()
                return
            await _store_run(
                db,
                turn,
                revision_no,
                state="failed" if turn.current_revision_no == revision_no else "superseded",
                provider=cfg.provider,
                model_id=cfg.model_id,
                error_code=error_code,
                max_attempts=ctx.settings.job_max_attempts,
            )


async def _check_citations(
    ctx: JobContext,
    output: ReplyAnalysisOutput,
    candidates: tuple[LexicalCandidate, ...],
    cfg: Any,
    session_id: uuid.UUID,
    turn_id: uuid.UUID,
    explanation_language: str,
) -> ReplyAnalysisOutput:
    """Check that each cited dictionary sense supports the feedback citing it (ADR 050).

    No call when nothing shown cites the dictionary. A failed check never fails the analysis
    (that would spend its attempts and lose feedback that is otherwise fine): the citations are
    removed instead, and the feedback is shown without a source."""
    claims = citation_claims(output, candidates)
    if not claims:
        return output
    try:
        checked, _ = await _timed(
            ctx,
            ctx.providers.analysis.check_citations(
                CitationCheckInput(
                    claims=claims, explanation_language="ja" if explanation_language == "ja" else "en"
                )
            ),
            stage="citation_check",
            provider=cfg.provider,
            model_id=cfg.model_id,
            session_id=session_id,
            turn_id=turn_id,
        )
    except ProviderError as exc:
        log.warning("citation check failed; citations removed", extra={"error_code": exc.code.value})
        return apply_citation_check(output, None)
    verdicts = {v.key: v.verdict for v in checked.verdicts}
    output = apply_citation_check(output, verdicts)
    return output.model_copy(update={"prompt_version": f"{output.prompt_version}+{checked.prompt_version}"})


async def _analysis_run_exists(db: AsyncSession, turn_id: uuid.UUID, revision_no: int) -> bool:
    found = await db.scalar(
        select(AnalysisRun.id).where(
            AnalysisRun.scope == "turn",
            AnalysisRun.turn_id == turn_id,
            AnalysisRun.revision_no == revision_no,
            AnalysisRun.model_role == ANALYSIS_ROLE,
        )
    )
    return found is not None


async def _store_run(
    db: AsyncSession,
    turn: Turn,
    revision_no: int,
    *,
    state: str,
    provider: str,
    model_id: str,
    prompt_version: str | None = None,
    schema_version: str | None = None,
    result: dict[str, object] | None = None,
    error_code: str | None = None,
    dictionary_version: str | None = None,
    items: ReplyAnalysisOutput | None = None,
    max_attempts: int,
) -> None:
    """Store the run (and its findings). A completed or failed run of an ended session changes
    the session's summary inputs, so a refresh is queued in the same transaction (M8)."""
    run = AnalysisRun(
        scope="turn",
        session_id=turn.session_id,
        turn_id=turn.id,
        revision_no=revision_no,
        model_role=ANALYSIS_ROLE,
        provider=provider,
        model_id=model_id,
        prompt_version=prompt_version,
        schema_version=schema_version,
        state=state,
        result_json=result,
        error_code=error_code,
        dictionary_version=dictionary_version,
    )
    db.add(run)
    if items is not None and revision_no is not None:
        await db.flush()  # run.id
        for position, item in enumerate(items.all_items()):
            db.add(
                FeedbackItem(
                    analysis_run_id=run.id,
                    source_turn_id=turn.id,
                    revision_no=revision_no,
                    item_key=item.id,
                    position=position,
                    category=item.category,
                    disposition=item.disposition,
                    verification_state=item.verification_state,
                    start_cp=item.start_cp,
                    end_cp=item.end_cp,
                    original_text=item.original_text,
                    suggestion=item.suggestion,
                    explanation=item.explanation,
                    lexical_kind=item.lexical_kind,
                    usage_status=item.usage_status,
                    dictionary_refs=[r.model_dump(mode="json") for r in item.dictionary_refs],
                    partner_question=item.partner_question,
                    verification_note=item.verification_note,
                )
            )
    if state in ("completed", "failed"):
        session = await db.get(ConversationSession, turn.session_id)
        if session is not None and session.status == "ended":
            await db.flush()  # the snapshot includes this run
            await enqueue_summary(db, session, max_attempts=max_attempts)
    await db.commit()


def _assessments(output: ReplyAnalysisOutput) -> dict[str, object]:
    """Per-category status and rationale; the items themselves are ``feedback_items`` rows."""
    return {
        category: {"status": a.status, "rationale": a.rationale}
        for category, a in (
            ("grammar", output.grammar),
            ("naturalness", output.naturalness),
            ("register", output.register_),
            ("loanword_usage", output.loanword_usage),
            ("responsiveness", output.responsiveness),
        )
    }


class SummarizeSessionHandler:
    """Conversation summary of an ended session (M8; TDD §6.3).

    Works only on the snapshot named by the job: if the session's inputs have changed since,
    a job for the new snapshot exists (queued by the change), so this one does nothing. The
    summary is stored only if the snapshot is still current at commit, under the session lock
    that transcript edits also take; otherwise it is stored as ``superseded`` without content
    and the current snapshot is queued. One completed summary per snapshot.
    """

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        session_id = uuid.UUID(job.payload["session_id"])
        cfg = ctx.providers.analysis_config
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id)
            if session is None or session.status != "ended":
                return
            snapshot = await load_snapshot(db, session)
            if snapshot.hash != job.payload["snapshot_hash"]:
                return
            existing = await summary_run(db, session_id, snapshot.hash)
            if existing is not None and existing.state == "completed":
                return
            language = (
                await db.scalar(
                    select(Profile.explanation_language).where(Profile.user_id == session.owner_user_id)
                )
                or "en"
            )
            whole, findings = await build_input(db, session, snapshot, explanation_language=language)

        budget = ctx.settings.summary_input_chars
        try:
            output, _ = await _timed(
                ctx,
                ctx.providers.analysis.analyze_session(summary_prompt.fit_input(whole, budget)),
                stage="session_analysis",
                provider=cfg.provider,
                model_id=cfg.model_id,
                session_id=session_id,
                turn_id=None,
            )
        except ProviderError as exc:
            # A request the server refuses is most often one too long for its window, if the
            # characters-to-tokens estimate was off: once more at half the size.
            if exc.code is not ProviderErrorCode.CONFIGURATION_ERROR:
                raise
            log.warning("summary refused; trying a shorter input", extra={"session_id": str(session_id)})
            output, _ = await _timed(
                ctx,
                ctx.providers.analysis.analyze_session(summary_prompt.fit_input(whole, budget // 2)),
                stage="session_analysis",
                provider=cfg.provider,
                model_id=cfg.model_id,
                session_id=session_id,
                turn_id=None,
            )
        result = verified_result(output, snapshot, findings)

        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id, with_for_update=True)
            existing = await summary_run(db, session_id, snapshot.hash)
            if session is None or session.status != "ended" or (existing and existing.state == "completed"):
                await db.commit()
                return
            current = await load_snapshot(db, session)
            fresh = current.hash == snapshot.hash
            db.add(
                AnalysisRun(
                    scope="session",
                    session_id=session_id,
                    model_role=SUMMARY_ROLE,
                    provider=output.provider,
                    model_id=output.model_id,
                    prompt_version=output.prompt_version,
                    schema_version=output.schema_version,
                    state="completed" if fresh else "superseded",
                    result_json=result if fresh else None,
                    source_snapshot_hash=snapshot.hash,
                )
            )
            if not fresh:
                await enqueue_summary(
                    db, session, max_attempts=ctx.settings.job_max_attempts, snapshot=current
                )
            await db.commit()
        log.info("summary stored" if fresh else "summary superseded", extra={"job_id": str(job.id)})

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        log.warning("summary failed permanently", extra={"job_id": str(job.id), "error_code": error_code})
        session_id = uuid.UUID(job.payload["session_id"])
        snapshot_hash = str(job.payload["snapshot_hash"])
        cfg = ctx.providers.analysis_config
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id, with_for_update=True)
            existing = await summary_run(db, session_id, snapshot_hash)
            if session is None or session.status != "ended" or (existing and existing.state == "completed"):
                await db.commit()
                return
            db.add(
                AnalysisRun(
                    scope="session",
                    session_id=session_id,
                    model_role=SUMMARY_ROLE,
                    provider=cfg.provider,
                    model_id=cfg.model_id,
                    state="failed",
                    error_code=error_code,
                    source_snapshot_hash=snapshot_hash,
                )
            )
            await db.commit()


class TitleSessionHandler:
    """A short session-list title from the conversation so far (analysis lane).

    Skips the call when the current title was made from at least as many turns, and stores the
    result only if that is still true at commit (under the session lock), so an older job never
    replaces a newer title. A failure leaves the title as it was; the list shows the scenario.
    """

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        session_id = uuid.UUID(job.payload["session_id"])
        cfg = ctx.providers.analysis_config
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id)
            if session is None or session.status == "deleting":
                return
            turns = await session_title.load_turns(db, session_id)
            if not any(t.speaker == "learner" for t in turns):
                return
            if session.title_source_turns is not None and session.title_source_turns >= len(turns):
                return
            language = (
                await db.scalar(
                    select(Profile.explanation_language).where(Profile.user_id == session.owner_user_id)
                )
                or "en"
            )
            context = SessionTitleInput(
                session_id=str(session_id),
                scenario=session.scenario,
                turns=tuple(turns),
                language="ja" if language == "ja" else "en",
            )

        output, _ = await _timed(
            ctx,
            ctx.providers.analysis.title_session(context),
            stage="session_title",
            provider=cfg.provider,
            model_id=cfg.model_id,
            session_id=session_id,
            turn_id=None,
        )

        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id, with_for_update=True)
            newer = session is not None and (
                session.title_source_turns is not None and session.title_source_turns >= len(turns)
            )
            if session is None or session.status == "deleting" or newer:
                await db.commit()
                return
            session.title = output.title
            session.title_provider, session.title_model_id = output.provider, output.model_id
            session.title_prompt_version = output.prompt_version
            session.title_generated_at = datetime.now(UTC)
            session.title_source_turns = len(turns)
            await db.commit()
        log.info("title stored", extra={"job_id": str(job.id)})

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        log.warning("title failed permanently", extra={"job_id": str(job.id), "error_code": error_code})


class ManageSceneHandler:
    """The scene manager after one AI reply (lane ``scene``, ADR 009).

    Reads the exchange as the learner had it, asks the manager for tool calls, checks and applies
    them (``app.domain.scenes.apply_calls``) and stores the next scene version. Stores nothing if
    a version from a later reply already exists, so a late retry never rolls the scene back.
    A failure only leaves the scene as it was; the conversation is unaffected.
    """

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        session_id = uuid.UUID(job.payload["session_id"])
        reply_id = uuid.UUID(job.payload["turn_id"])
        cfg = ctx.providers.scene_manager_config
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id)
            reply = await db.get(Turn, reply_id)
            if session is None or reply is None or session.status in ("ended", "deleting"):
                return
            if await self._superseded(db, session_id, reply):
                return
            state = await scenes.latest_state(db, session_id) or SceneState()
            turns = await scenes.load_turns(
                db,
                session_id,
                upto_sequence_no=reply.sequence_no,
                limit=ctx.settings.scene_manager_history_turns,
            )
            if not turns or turns[-1].speaker != "assistant":
                return  # nothing heard of this reply
            objectives = await scenes.objectives(db, session_id)
            scenario = SCENARIOS_BY_ID.get(session.scenario)
            narration = (
                await scenes.narration_due(
                    db,
                    session_id,
                    state,
                    events=ctx.settings.scene_narration_min_replies,
                    actions=ctx.settings.scene_action_min_replies,
                )
                if scenario is None or scenario.events
                else None  # nothing interrupts a story (ADR 036)
            )
            actor = await scenes.partner_subject(db, session) if narration == "character" else None
            setup = load_setup(session.setup)
            persona = persona_for(session.scenario, session_id, setup)
            # A group scene: either partner may act (ADR 048).
            companion, second_actor = scenes.second_partner(session, setup, persona)
            context = SceneManagerInput(
                session_id=str(session_id),
                scenario=session.scenario,
                target_register=session.register,
                state=state,
                tools=tuple(tool_schemas(state, objectives)),
                turns=tuple(turns),
                objectives=objectives,
                skill_level=session.skill_level,
                situation=setup.situation if setup else None,
                partner=f"{persona.name}, {persona.described or persona.who}",
                companion=companion,
                # Sexual actions only where adult talk is allowed (ADR 047); only partner actions use it.
                adult=narration == "character"
                and ctx.settings.adult_content
                and await scenes.adult_actions(db, session, setup, persona, state),
            )

        # How the partner feels (ADR 030) is asked at the same time; it only changes the robot's face.
        feeling_task = asyncio.create_task(self._feel(ctx, context, reply_id))
        try:
            output, _ = await _timed(
                ctx,
                ctx.providers.scene_manager.manage(context),
                stage="scene_manager",
                provider=cfg.provider,
                model_id=cfg.model_id,
                session_id=session_id,
                turn_id=reply_id,
            )
        except BaseException:
            feeling_task.cancel()
            raise
        calls, versions = output.calls, [output.prompt_version]
        if tracks_moves(state) and not any(c.name == "end_conversation" for c in calls):
            moved = await self._ask(
                ctx, context.model_copy(update={"moves": True, "tools": tuple(move_tools())}), reply_id
            )
            if moved is not None:
                calls += moved.calls
                versions.append(moved.prompt_version)
        new_state, applied = apply_calls(state, calls, reply_turn_id=str(reply_id), objectives=objectives)
        apart = new_state.setting is not None and new_state.setting.together is None
        happened = (
            await self._narrate(ctx, context, new_state, reply_id, narration)
            if narration
            and new_state.wrap_up is None
            and new_state.move_offer is None
            and not (narration == "character" and apart)  # nobody sees them, as on the phone
            else None
        )

        feeling = await feeling_task

        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id, with_for_update=True)
            reply = await db.get(Turn, reply_id)
            if session is None or reply is None or session.status == "deleting":
                await db.commit()
                return
            if await self._superseded(db, session_id, reply):
                await db.commit()
                return
            # Once the learner has said something else, a line would appear out of order.
            spoken_since = await db.scalar(
                select(Turn.id).where(Turn.session_id == session_id, Turn.sequence_no > reply.sequence_no)
            )
            current = await scenes.latest(db, session_id)
            now = SceneState.model_validate(current.state) if current else SceneState()
            if now != state:  # the learner answered an offer in the meantime (ADR 023)
                new_state, applied = apply_calls(
                    now, calls, reply_turn_id=str(reply_id), objectives=objectives
                )
            if happened is not None and new_state.move_offer is None:
                versions.append(happened.prompt_version)
                new_state, narrated = apply_calls(
                    new_state,
                    happened.calls,
                    reply_turn_id=str(reply_id),
                    narration=narration if spoken_since is None else None,
                    actor=actor,
                    second_actor=second_actor,
                )
                applied += narrated
            if feeling is not None:
                felt = PartnerFeeling(
                    feeling=feeling.feeling,
                    after_turn_id=str(reply_id),
                    prompt_version=feeling.prompt_version,
                )
                new_state = new_state.model_copy(update={"feeling": felt})
            db.add(
                SceneStateRow(
                    session_id=session_id,
                    version=(current.version + 1) if current else 1,
                    source_turn_id=reply_id,
                    state=new_state.model_dump(mode="json"),
                    calls=[a.as_json() for a in applied],
                    provider=output.provider,
                    model_id=output.model_id,
                    prompt_version="+".join(versions),
                )
            )
            await db.commit()
        log.info(
            "scene updated",
            extra={"job_id": str(job.id), "calls": len(applied), "rejected": sum(not a.ok for a in applied)},
        )

    async def _narrate(
        self,
        ctx: JobContext,
        context: SceneManagerInput,
        state: SceneState,
        reply_id: uuid.UUID,
        kind: NarrationKind,
    ) -> SceneManagerOutput | None:
        """Asks for something to happen (ADR 014) or for what the partner does (ADR 024)."""
        update: dict[str, Any] = {"state": state}
        if kind == "character":
            # The partner may do something luck decides: the server draws it (ADR 034).
            chance = scenes.draw_chance()
            request = context.model_copy(
                update=update
                | {
                    "tools": tuple(action_tools(second=context.companion is not None)),
                    "action": True,
                    "chance": chance,
                }
            )
            output = await self._ask(ctx, request, reply_id)
            if output is None:
                return None
            calls, problem = scenes.settle_luck(output.calls, chance)
            if problem:  # once more, told why; then nothing rather than a guessed outcome
                output = await self._ask(ctx, request.model_copy(update={"refused": problem}), reply_id)
                if output is None:
                    return None
                calls, problem = scenes.settle_luck(output.calls, chance)
                if problem:
                    log.info("partner action dropped: no outcome", extra={"turn_id": str(reply_id)})
                    return None
            # The draws are kept with the call, so outcomes can be checked against them later.
            calls = tuple(
                ToolCall(c.name, {**c.arguments, "chance": chance}) if c.name == "act" else c for c in calls
            )
            return output.model_copy(update={"calls": calls})
        else:
            events = sum(n.kind == "event" for n in state.narrations)
            ideas = next_ideas(context.scenario, uuid.UUID(context.session_id), events)
            update |= {"tools": tuple(narration_tools()), "narration": True, "ideas": ideas}
        return await self._ask(ctx, context.model_copy(update=update), reply_id)

    @staticmethod
    async def _feel(ctx: JobContext, context: SceneManagerInput, reply_id: uuid.UUID) -> FeelingOutput | None:
        """How the partner feels (ADR 030), or None if unknown: a failure or a word not on the list
        leaves the robot's face as it was."""
        cfg = ctx.providers.scene_manager_config
        try:
            output, _ = await _timed(
                ctx,
                ctx.providers.scene_manager.feel(context),
                stage="scene_feeling",
                provider=cfg.provider,
                model_id=cfg.model_id,
                session_id=uuid.UUID(context.session_id),
                turn_id=reply_id,
            )
        except ProviderError as exc:
            log.warning(
                "scene_feeling failed", extra={"turn_id": str(reply_id), "error_code": exc.code.value}
            )
            return None
        return output if output.feeling in FEELINGS else None

    @staticmethod
    async def _ask(
        ctx: JobContext, request: SceneManagerInput, reply_id: uuid.UUID
    ) -> SceneManagerOutput | None:
        """A further request about the same exchange. If it fails, nothing happens or nobody
        moves; the record of the exchange is kept."""
        cfg = ctx.providers.scene_manager_config
        stage = (
            "scene_narration" if request.narration else "scene_action" if request.action else "scene_moves"
        )
        try:
            output, _ = await _timed(
                ctx,
                ctx.providers.scene_manager.manage(request),
                stage=stage,
                provider=cfg.provider,
                model_id=cfg.model_id,
                session_id=uuid.UUID(request.session_id),
                turn_id=reply_id,
            )
        except ProviderError as exc:
            log.warning(f"{stage} failed", extra={"turn_id": str(reply_id), "error_code": exc.code.value})
            return None
        return output

    @staticmethod
    async def _superseded(db: AsyncSession, session_id: uuid.UUID, reply: Turn) -> bool:
        """A version for this reply or a later one already exists."""
        later = await db.scalar(
            select(func.count())
            .select_from(SceneStateRow)
            .join(Turn, Turn.id == SceneStateRow.source_turn_id)
            .where(SceneStateRow.session_id == session_id, Turn.sequence_no >= reply.sequence_no)
        )
        return bool(later)

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        log.warning(
            "scene manager failed permanently", extra={"job_id": str(job.id), "error_code": error_code}
        )


class LocateSceneHandler:
    """Reads where the characters are from the scene the learner described (lane ``scene``,
    ADR 022) and completes the starting scene (version 0) with it. A failure only leaves the
    place unknown until the conversation shows it."""

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        session_id = uuid.UUID(job.payload["session_id"])
        cfg = ctx.providers.scene_manager_config
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id)
            start = await scenes.latest(db, session_id)
            if session is None or start is None or not self._wanted(session, start):
                return
            setup = load_setup(session.setup)
            context = SceneManagerInput(
                session_id=str(session_id),
                scenario=session.scenario,
                target_register=session.register,
                state=SceneState.model_validate(start.state),
                tools=tuple(locate_tools()),
                turns=(),
                skill_level=session.skill_level,
                situation=setup.situation if setup else None,
                partner=setup.partner if setup else None,
                locate=True,
            )
        output, _ = await _timed(
            ctx,
            ctx.providers.scene_manager.manage(context),
            stage="scene_location",
            provider=cfg.provider,
            model_id=cfg.model_id,
            session_id=session_id,
            turn_id=None,
        )
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id, with_for_update=True)
            start = await scenes.latest(db, session_id)
            if session is None or start is None or not self._wanted(session, start):
                return
            state, applied = apply_calls(
                SceneState.model_validate(start.state), starting_calls(output.calls), reply_turn_id=""
            )
            start.state = state.model_dump(mode="json")
            start.calls = [a.as_json() for a in applied]
            start.provider, start.model_id = output.provider, output.model_id
            start.prompt_version = output.prompt_version
            await db.commit()

    @staticmethod
    def _wanted(session: ConversationSession, latest: SceneStateRow) -> bool:
        """Only the starting scene is completed, once. After a first exchange the manager sees for
        itself that the place is not known."""
        return (
            session.status not in ("ended", "deleting")
            and latest.version == 0
            and latest.provider is None
            and SceneState.model_validate(latest.state).setting is None
        )

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        log.warning("locating failed", extra={"job_id": str(job.id), "error_code": error_code})


class CastVoiceHandler:
    """Finds a voice for a partner the learner described (lane ``scene``, ADR 019). If the model
    fails, the configured voice is proposed instead; the learner can change either."""

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        session_id = uuid.UUID(job.payload["session_id"])
        cfg = ctx.providers.scene_manager_config
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id)
            if session is None or not voices.choosing_voice(session):
                return  # the learner already picked one
            setup = load_setup(session.setup)
            persona = persona_for(session.scenario, session_id, setup)
            context = VoiceCastingInput(
                partner=persona.described or persona.who,
                name=persona.name,
                situation=setup.situation if setup else None,
                voices=ctx.providers.tts_voices,
            )
        output, _ = await _timed(
            ctx,
            ctx.providers.scene_manager.cast_voice(context),
            stage="voice_casting",
            provider=cfg.provider,
            model_id=cfg.model_id,
            session_id=session_id,
            turn_id=None,
        )
        if output.voice not in {v.id for v in context.voices}:
            raise ProviderError(
                ProviderErrorCode.INVALID_RESPONSE,
                role="scene_manager",
                provider=output.provider,
                message="unknown voice",
            )
        await self._store(
            ctx,
            session_id,
            VoiceCasting(
                state="ready",
                voice=output.voice,
                source="model",
                provider=output.provider,
                model_id=output.model_id,
                prompt_version=output.prompt_version,
            ),
        )

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        await self._store(
            ctx,
            uuid.UUID(job.payload["session_id"]),
            VoiceCasting(state="ready", voice=ctx.providers.tts_voice, source="default"),
        )

    @staticmethod
    async def _store(ctx: JobContext, session_id: uuid.UUID, casting: VoiceCasting) -> None:
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id, with_for_update=True)
            if session is not None:
                session.voice_casting = casting.model_dump()
                await db.commit()


class GenerateObjectivesHandler:
    """Writes the objectives a learner asked for (lane ``scene``, ADR 011).

    Uses the scene-manager model; the result is checked by ``clean_objectives``. Too few usable
    objectives is an invalid response, and any permanent failure stores template objectives
    instead, so the learner always gets some. Written once: a record that is already ready is
    left alone.
    """

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        session_id = uuid.UUID(job.payload["session_id"])
        cfg = ctx.providers.scene_manager_config
        async with ctx.sessionmaker() as db:
            row = await db.get(SessionObjectivesRow, session_id)
            session = await db.get(ConversationSession, session_id)
            if row is None or row.state == "ready" or session is None or session.status == "deleting":
                return
            state = await scenes.latest_state(db, session_id)
            setup = load_setup(session.setup)
            context = ObjectivesInput(
                scenario=session.scenario,
                target_register=session.register,
                skill_level=session.skill_level,
                language=await _explanation_language(db, session),
                restaurant=state.restaurant if state else None,
                situation=setup.situation if setup else None,
                partner=setup.partner if setup else None,
            )

        output, _ = await _timed(
            ctx,
            ctx.providers.scene_manager.generate_objectives(context),
            stage="objectives",
            provider=cfg.provider,
            model_id=cfg.model_id,
            session_id=session_id,
            turn_id=None,
        )
        items = clean_objectives(list(output.texts))
        if items is None:
            raise ProviderError(
                ProviderErrorCode.INVALID_RESPONSE,
                role="scene_manager",
                provider=output.provider,
                message="too few usable objectives",
            )
        await self._store(
            ctx,
            session_id,
            items,
            source="model",
            provenance=(output.provider, output.model_id, output.prompt_version),
        )
        log.info("objectives stored", extra={"job_id": str(job.id), "count": len(items)})

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        session_id = uuid.UUID(job.payload["session_id"])
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id)
            if session is None:
                return
            language = await _explanation_language(db, session)
        items = template_objectives(session.scenario, session_id, language)
        await self._store(ctx, session_id, items, source="template", provenance=None)
        log.warning(
            "objectives fell back to templates", extra={"job_id": str(job.id), "error_code": error_code}
        )

    @staticmethod
    async def _store(
        ctx: JobContext,
        session_id: uuid.UUID,
        items: tuple[Objective, ...],
        *,
        source: str,
        provenance: tuple[str, str, str] | None,
    ) -> None:
        async with ctx.sessionmaker() as db:
            row = await db.get(SessionObjectivesRow, session_id, with_for_update=True)
            if row is None or row.state == "ready":
                await db.commit()
                return
            row.state = "ready"
            row.source = source
            row.items = [o.model_dump() for o in items]
            row.provider, row.model_id, row.prompt_version = provenance or (None, None, None)
            row.ready_at = datetime.now(UTC)
            await db.commit()


async def _explanation_language(db: AsyncSession, session: ConversationSession) -> Literal["en", "ja"]:
    language = await db.scalar(
        select(Profile.explanation_language).where(Profile.user_id == session.owner_user_id)
    )
    return "ja" if language == "ja" else "en"


class PurgeSessionHandler:
    """Deletes a session marked ``deleting`` and its audio objects (M8; ``app.services.deletion``).
    Every step is repeatable; storage errors and still-running jobs are retried with backoff."""

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        session_id = uuid.UUID(job.payload["session_id"])
        async with ctx.sessionmaker() as db:
            if await deletion.stop_session_jobs(db, session_id):
                raise deletion.PurgeBusy("a job of the session is still running")
        async with ctx.sessionmaker() as db:
            keys = await deletion.detach_content(db, session_id)
        if keys is None:
            return
        for key in keys:
            try:
                await ctx.audio_store.delete(key)
            except AudioObjectNotFound:
                pass  # an invalid key names no object
        async with ctx.sessionmaker() as db:
            await deletion.finish(db, session_id)
        log.info("session purged", extra={"job_id": str(job.id), "audio_objects": len(keys)})

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        # The session stays hidden (``deleting``) with its pending keys listed; see README, Data.
        log.error("session purge failed", extra={"job_id": str(job.id), "error_code": error_code})


async def target_deleted(ctx: JobContext, job: ClaimedJob) -> bool:
    """True if the job's session is being deleted (or is gone): the job must not call any
    provider with its content. The purge job itself is exempt."""
    if job.kind == deletion.KIND_PURGE_SESSION:
        return False
    async with ctx.sessionmaker() as db:
        if "turn_id" in job.payload:
            status = await db.scalar(
                select(ConversationSession.status)
                .join(Turn, Turn.session_id == ConversationSession.id)
                .where(Turn.id == uuid.UUID(job.payload["turn_id"]))
            )
        elif "session_id" in job.payload:
            status = await db.scalar(
                select(ConversationSession.status).where(
                    ConversationSession.id == uuid.UUID(job.payload["session_id"])
                )
            )
        else:
            return False
    return status is None or status == "deleting"


class ReviewStoryHandler:
    """The story review after a storytelling session (lane ``analysis``, ADR 036)."""

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        session_id = uuid.UUID(job.payload["session_id"])
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id)
            if session is None or session.status == "deleting":
                return
            profile = await db.get(Profile, session.owner_user_id)
            await story.make_review(
                db,
                session_id,
                ctx.providers.analysis,
                skill_level=profile.skill_level if profile else "beginner",
                explanation_language="ja" if profile and profile.explanation_language == "ja" else "en",
            )
        log.info("story review stored", extra={"job_id": str(job.id)})

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        async with ctx.sessionmaker() as db:
            await story.mark_failed(db, uuid.UUID(job.payload["session_id"]))
        log.warning("story review failed", extra={"job_id": str(job.id), "error_code": error_code})


class SuggestStudyHandler:
    """Words to study after a session (lane ``analysis``, ADR 032). The model proposes; the
    service keeps only words found in the session and the dictionary."""

    async def run(self, ctx: JobContext, job: ClaimedJob) -> None:
        session_id = uuid.UUID(job.payload["session_id"])
        async with ctx.sessionmaker() as db:
            session = await db.get(ConversationSession, session_id)
            if session is None or session.status == "deleting":
                return
            profile = await db.get(Profile, session.owner_user_id)
            await study.make_suggestions(
                db,
                session_id,
                ctx.providers.analysis,
                ctx.providers.dictionary,
                skill_level=profile.skill_level if profile else "beginner",
                explanation_language="ja" if profile and profile.explanation_language == "ja" else "en",
            )
        log.info("study suggestions stored", extra={"job_id": str(job.id)})

    async def on_permanent_failure(self, ctx: JobContext, job: ClaimedJob, error_code: str) -> None:
        async with ctx.sessionmaker() as db:
            await study.mark_failed(db, uuid.UUID(job.payload["session_id"]))
        log.warning("study suggestions failed", extra={"job_id": str(job.id), "error_code": error_code})


HANDLERS: dict[str, Handler] = {
    KIND_TRANSCRIBE: TranscribeTurnHandler(),
    KIND_CONVERSATION_REPLY: ConversationReplyHandler(),
    KIND_OPEN_CONVERSATION: OpenConversationHandler(),
    KIND_SYNTHESIZE: SynthesizeReplyHandler(),
    KIND_PARTNER_CHIME: PartnerChimeHandler(),
    KIND_ANALYZE_REPLY: AnalyzeReplyHandler(),
    KIND_SUMMARIZE_SESSION: SummarizeSessionHandler(),
    session_title.KIND_TITLE_SESSION: TitleSessionHandler(),
    memory.KIND_EMBED_MEMORY: EmbedMemoryHandler(),
    scenes.KIND_MANAGE_SCENE: ManageSceneHandler(),
    scenes.KIND_GENERATE_OBJECTIVES: GenerateObjectivesHandler(),
    scenes.KIND_LOCATE_SCENE: LocateSceneHandler(),
    voices.KIND_CAST_VOICE: CastVoiceHandler(),
    deletion.KIND_PURGE_SESSION: PurgeSessionHandler(),
    study.KIND_SUGGEST_STUDY: SuggestStudyHandler(),
    story.KIND_REVIEW_STORY: ReviewStoryHandler(),
}
