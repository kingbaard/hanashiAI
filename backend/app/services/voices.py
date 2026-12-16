"""The partner's voice (ADR 019): proposed when the session is created, confirmed by the learner
before the conversation begins."""

from __future__ import annotations

import io
import uuid
import wave
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ConversationSession, User
from app.db.models import Turn as TurnRow
from app.domain.personas import companion_for, persona_for
from app.domain.setup import load_setup
from app.domain.voices import Voice, VoiceCasting, friend_voice, match_voice
from app.jobs.queue import enqueue
from app.providers.errors import ProviderError
from app.providers.protocols import SpeechSynthesizer
from app.providers.types import SynthesizedAudio
from app.schemas.sessions import Session
from app.schemas.voices import FriendVoice, SessionVoices, VoiceOut
from app.services.errors import DomainError, NotFound
from app.services.turns import KIND_SYNTHESIZE, SessionNotActive, dedupe_key

KIND_CAST_VOICE = "cast_voice"
SAMPLE_TEXT = "こんにちは。今日は、どんな一日でしたか。"
# VOICEVOX stops about 0.1 s after the last sound; browsers may cut that short and swallow the end
# of the word. Bumped with the sample's audio so that browsers do not keep an old copy.
SAMPLE_PADDING_SECONDS = 0.5
SAMPLE_VERSION = 2


def with_silence(audio: bytes, seconds: float) -> bytes:
    """A WAV file with ``seconds`` of silence added at the end; anything else unchanged."""
    try:
        with wave.open(io.BytesIO(audio)) as source:
            params, frames = source.getparams(), source.readframes(source.getnframes())
    except (wave.Error, EOFError):
        return audio
    silence = b"\0" * (int(params.framerate * seconds) * params.sampwidth * params.nchannels)
    out = io.BytesIO()
    with wave.open(out, "wb") as target:
        target.setparams(params)
        target.writeframes(frames + silence)
    return out.getvalue()


class UnknownVoice(DomainError):
    code = "unknown_voice"
    status_code = 422


class SampleUnavailable(DomainError):
    code = "voice_sample_unavailable"
    status_code = 503


def choosing_voice(session: ConversationSession) -> bool:
    """Whether the learner has yet to confirm the partner's voice."""
    return session.voice_casting is not None and session.voice is None and session.status != "ended"


async def start_casting(
    db: AsyncSession, session: ConversationSession, voices: Sequence[Voice], *, max_attempts: int
) -> None:
    """Propose a voice for a new session's partner: at once for the app's own partners, by a
    background job for one the learner described. Does not commit."""
    if len(voices) < 2:
        return  # nothing to choose: the configured voice is used
    setup = load_setup(session.setup)
    if setup is not None and (setup.partner or setup.partner_name):
        session.voice_casting = VoiceCasting(state="pending").model_dump()
        await enqueue(
            db,
            kind=KIND_CAST_VOICE,
            lane="scene",
            dedupe_key=f"{KIND_CAST_VOICE}:{session.id}",
            payload={"session_id": str(session.id)},
            max_attempts=max_attempts,
            priority=10,  # the learner is waiting for it, unlike for the objectives
        )
        return
    persona = persona_for(session.scenario, session.id, setup)
    voice = match_voice(voices, gender=persona.gender, age=persona.age, seed=session.id.int)
    session.voice_casting = VoiceCasting(state="ready", voice=voice.id, source="rule").model_dump()


async def _owned(
    db: AsyncSession, owner: User, session_id: uuid.UUID, *, for_update: bool = False
) -> ConversationSession:
    from app.services.sessions import _load

    return await _load(db, owner, session_id, for_update=for_update)


async def session_voices(
    db: AsyncSession, owner: User, session_id: uuid.UUID, voices: Sequence[Voice]
) -> SessionVoices:
    session = await _owned(db, owner, session_id)
    casting = VoiceCasting.model_validate(session.voice_casting or {"state": "ready"})
    offered = {v.id for v in voices}
    suggested = casting.voice if casting.voice in offered else None
    return SessionVoices(
        state=casting.state,
        suggested=suggested,
        chosen=session.voice,
        friend=_friend_voice(session, voices, session.voice or suggested),
        items=[
            VoiceOut(
                id=v.id,
                name=v.name,
                description=v.description,
                gender=v.gender,
                credit=v.credit,
                sample_url=f"/api/v1/voices/{v.id}/sample?v={SAMPLE_VERSION}",
            )
            for v in voices
        ],
    )


def _friend_voice(
    session: ConversationSession, voices: Sequence[Voice], partner_voice: str | None
) -> FriendVoice | None:
    """The second partner's voice in a group scene (ADR 048); None with one partner."""
    setup = load_setup(session.setup)
    if setup is None or not setup.with_friend or not voices:
        return None
    friend = companion_for(session.id, persona_for(session.scenario, session.id, setup), setup)
    matched = friend_voice(
        voices, partner_voice or voices[0].id, None, gender=friend.gender, age=friend.age, seed=friend.seed
    )
    chosen = session.friend_voice if any(v.id == session.friend_voice for v in voices) else None
    return FriendVoice(name=friend.name, suggested=matched, chosen=chosen)


async def choose_voice(
    db: AsyncSession,
    owner: User,
    session_id: uuid.UUID,
    voice: str,
    voices: Sequence[Voice],
    *,
    max_attempts: int,
    friends: str | None = None,
) -> Session:
    """Confirm the partner's voice, and in a group scene the second partner's (``friends``,
    ADR 048). An opening line already written (ADR 018) waited for it."""
    from app.services.sessions import get_session

    # The session lock orders this against the job that finishes the opening line.
    session = await _owned(db, owner, session_id, for_update=True)
    try:
        offered = {v.id for v in voices}
        if voice not in offered or (friends is not None and friends not in offered):
            raise UnknownVoice("this voice is not offered")
        if session.status == "ended":
            raise SessionNotActive("session is ended")
        session.voice = voice
        setup = load_setup(session.setup)
        if friends is not None and setup is not None and setup.with_friend:
            session.friend_voice = friends
        await speak_opening(db, session, max_attempts=max_attempts)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return await get_session(db, owner, session_id)


async def speak_opening(db: AsyncSession, session: ConversationSession, *, max_attempts: int) -> None:
    """Queue speech for a written opening line once the voice is known. Does not commit; call
    with the session locked, after either of the two is done."""
    if choosing_voice(session):
        return
    opening = await db.scalar(
        select(TurnRow).where(
            TurnRow.session_id == session.id,
            TurnRow.speaker == "assistant",
            TurnRow.in_reply_to_turn_id.is_(None),
        )
    )
    if opening is None or opening.status != "completed" or opening.ai_audio_status != "pending":
        return
    await enqueue(
        db,
        kind=KIND_SYNTHESIZE,
        lane="voice",
        dedupe_key=dedupe_key(KIND_SYNTHESIZE, opening.id),
        payload={"turn_id": str(opening.id)},
        max_attempts=max_attempts,
        priority=10,
    )


async def sample(
    tts: SpeechSynthesizer, voices: Sequence[Voice], voice: str, cache: dict[str, SynthesizedAudio]
) -> SynthesizedAudio:
    """A short fixed phrase in one of the offered voices, synthesized once per API process."""
    if voice not in {v.id for v in voices}:
        raise NotFound("voice not found")
    if voice not in cache:
        try:
            made = await tts.synthesize(SAMPLE_TEXT, voice=voice)
            cache[voice] = made.model_copy(update={"audio": with_silence(made.audio, SAMPLE_PADDING_SECONDS)})
        except ProviderError as exc:
            raise SampleUnavailable("the voice sample could not be produced") from exc
    return cache[voice]
