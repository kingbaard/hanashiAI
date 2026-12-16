"""SQLAlchemy models (TDD §4.1). Only tables used by implemented milestones exist."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, REAL, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

SESSION_STATUSES = ("active", "paused", "ended", "deleting")
REGISTERS = ("casual", "polite", "formal")
SKILL_LEVELS = ("beginner", "intermediate", "advanced")
EXPLANATION_LANGUAGES = ("en", "ja")
ANALYSIS_RUN_STATES = ("completed", "failed", "superseded")
FEEDBACK_CATEGORIES = ("grammar", "naturalness", "register", "loanword_usage", "responsiveness")
FEEDBACK_DISPOSITIONS = ("correct", "correction", "suggestion", "uncertain")
VERIFICATION_STATES = ("accepted", "abstained", "disputed")
LEXICAL_KINDS = ("established_loanword", "wasei_eigo", "false_friend", "code_switch", "other")
LEXICAL_USAGE_STATUSES = ("appropriate", "context_limited", "meaning_mismatch", "uncertain")
STUDY_KINDS = ("vocabulary", "grammar")
STUDY_RATINGS = ("again", "hard", "good", "easy")
STUDY_REVIEW_SOURCES = ("study", "conversation")
SUGGESTION_STATES = ("pending", "ready", "failed")
STORY_REVIEW_STATES = ("pending", "ready", "failed", "too_short")
DRILL_KINDS = ("fill_blank", "use_pattern")
DRILL_VERDICTS = ("correct", "incorrect", "unsure")
DRILL_VERDICT_SOURCES = ("exact", "model")


def _in(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class _Timestamps:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class User(Base):
    """MVP demo (ADR 002): exactly one row with ``is_demo``; OIDC identity columns stay null."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("oidc_issuer", "oidc_subject"),
        CheckConstraint("is_demo OR (oidc_issuer IS NOT NULL AND oidc_subject IS NOT NULL)", name="identity"),
        Index("uq_users_single_demo", "is_demo", unique=True, postgresql_where=text("is_demo")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    oidc_issuer: Mapped[str | None] = mapped_column(Text)
    oidc_subject: Mapped[str | None] = mapped_column(Text)
    is_demo: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (
        CheckConstraint(_in("explanation_language", EXPLANATION_LANGUAGES), name="explanation_language"),
        CheckConstraint(_in("skill_level", SKILL_LEVELS), name="skill_level"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    explanation_language: Mapped[str] = mapped_column(String(8), server_default="en", nullable=False)
    skill_level: Mapped[str] = mapped_column(String(32), server_default="beginner", nullable=False)
    display_preferences: Mapped[dict[str, Any]] = mapped_column(
        JSONB, server_default=text("""'{"furigana": true}'::jsonb"""), nullable=False
    )
    # A slower partner that thinks before each reply (ADR 038); read at every reply.
    partner_thinks: Mapped[bool] = mapped_column(Boolean, server_default=false(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class ConversationSession(_Timestamps, Base):
    __tablename__ = "sessions"
    __table_args__ = (
        CheckConstraint(_in("status", SESSION_STATUSES), name="status"),
        CheckConstraint(_in("register", REGISTERS), name="register"),
        CheckConstraint(_in("skill_level", SKILL_LEVELS), name="skill_level"),
        CheckConstraint(
            "(status = 'ended') = (ended_at IS NOT NULL) OR status = 'deleting'", name="ended_at"
        ),
        CheckConstraint(
            "(status = 'deleting') = (deletion_requested_at IS NOT NULL)", name="deletion_requested_at"
        ),
        CheckConstraint(
            "(title IS NULL) = (title_provider IS NULL) AND (title IS NULL) = (title_model_id IS NULL) "
            "AND (title IS NULL) = (title_generated_at IS NULL) "
            "AND (title IS NULL) = (title_source_turns IS NULL)",
            name="title_provenance",
        ),
        Index("ix_sessions_owner_created", "owner_user_id", text("created_at DESC")),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    scenario: Mapped[str] = mapped_column(String(64), nullable=False)
    register: Mapped[str] = mapped_column(String(16), nullable=False)
    # Snapshot of the profile's skill level when the session started (FR-002).
    skill_level: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), server_default="active", nullable=False)
    analysis_generation: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    # Speaking style of the AI partner, fixed at creation (ADR 007; app.domain.styles).
    speaking_style: Mapped[str] = mapped_column(String(32), server_default="standard", nullable=False)
    # The learner's own situation and partner (ADR 017; app.domain.setup), fixed at creation.
    setup: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # Grammar points the learner chose to use in this session (ADR 035): catalogue IDs.
    grammar_goals: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), nullable=False
    )
    # ADR 019: the voice the learner confirmed for the partner (the TTS provider's ID), and the
    # one proposed for them (app.domain.voices.VoiceCasting). Both null: the configured voice.
    voice: Mapped[str | None] = mapped_column(String(64))
    voice_casting: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    # ADR 048: the voice chosen for the second partner of a group scene; null: matched to them.
    friend_voice: Mapped[str | None] = mapped_column(String(64))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # M8 deletion: set when the learner deletes the session (status ``deleting``, hidden from
    # every read). ``purge_audio_keys`` is the outbox of audio objects still to remove after the
    # session's turns are gone; the row itself is deleted once it is empty (TDD §4.1, §9).
    deletion_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    purge_audio_keys: Mapped[list[str]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb"), nullable=False
    )
    # AI-written title for the session list, with its provenance (app.services.session_title).
    title: Mapped[str | None] = mapped_column(String(120))
    title_provider: Mapped[str | None] = mapped_column(String(64))
    title_model_id: Mapped[str | None] = mapped_column(String(200))
    title_prompt_version: Mapped[str | None] = mapped_column(String(64))
    title_generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Turns the title was made from: an older job (fewer turns) never replaces a newer title.
    title_source_turns: Mapped[int | None] = mapped_column(Integer)


TURN_STATUSES = ("queued", "processing", "completed", "failed")
JOB_STATES = ("queued", "running", "succeeded", "failed")
JOB_LANES = ("voice", "analysis", "scene")


class Turn(_Timestamps, Base):
    """One learner utterance or one AI reply, in chronological ``sequence_no`` order.

    Learner turns carry the idempotency fingerprint of the submission and point at their
    current transcript revision. Assistant turns are immutable replies; ``in_reply_to_turn_id``
    is unique, so a learner turn can never receive two replies (no duplicate AI turns on retry).
    """

    __tablename__ = "turns"
    __table_args__ = (
        UniqueConstraint("session_id", "sequence_no"),
        Index(
            "uq_turns_session_client_turn",
            "session_id",
            "client_turn_id",
            unique=True,
            postgresql_where=text("client_turn_id IS NOT NULL"),
        ),
        Index(
            "uq_turns_session_idempotency_key",
            "session_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        CheckConstraint("speaker IN ('learner', 'assistant')", name="speaker"),
        CheckConstraint("sequence_no >= 1", name="sequence_no"),
        CheckConstraint(_in("status", TURN_STATUSES), name="status"),
        CheckConstraint("input_mode IS NULL OR input_mode IN ('text', 'voice')", name="input_mode"),
        CheckConstraint(
            # An assistant turn answers a learner turn, opens the session (ADR 018), or reacts to
            # the learner's /do (ADR 034).
            "CASE WHEN speaker = 'assistant' "
            "THEN in_reply_to_turn_id IS NOT NULL OR sequence_no = 1 OR reaction "
            "ELSE in_reply_to_turn_id IS NULL AND NOT reaction END",
            name="assistant_reply_link",
        ),
        CheckConstraint("stage IS NULL OR stage IN ('transcribing', 'replying')", name="stage"),
        CheckConstraint(
            "reaction_cause IS NULL OR "
            "(reaction AND reaction_cause IN ('action', 'response', 'poke', 'partner'))",
            name="reaction_cause",
        ),
        CheckConstraint(
            "error_stage IS NULL OR error_stage IN ('asr', 'conversation', 'tts')", name="error_stage"
        ),
        CheckConstraint(
            "ai_audio_status IS NULL OR ai_audio_status IN ('pending', 'ready', 'failed')",
            name="ai_audio_status",
        ),
        CheckConstraint(
            "input_mode IS DISTINCT FROM 'voice' OR audio_key IS NOT NULL", name="voice_has_audio"
        ),
        CheckConstraint("ai_heard_chunks IS NULL OR ai_heard_chunks >= 0", name="ai_heard_chunks"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    speaker: Mapped[str] = mapped_column(String(16), nullable=False)
    sequence_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    client_turn_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    raw_asr_text: Mapped[str | None] = mapped_column(Text)
    current_revision_no: Mapped[int | None] = mapped_column(Integer)
    audio_key: Mapped[str | None] = mapped_column(Text)
    ai_text: Mapped[str | None] = mapped_column(Text)
    ai_audio_key: Mapped[str | None] = mapped_column(Text)
    input_mode: Mapped[str | None] = mapped_column(String(8))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))
    request_fingerprint: Mapped[str | None] = mapped_column(String(64))
    # A partner line of its own after the learner's /do, answering no learner turn (ADR 034).
    reaction: Mapped[bool] = mapped_column(Boolean, server_default=false(), nullable=False)
    # What it answered, to make it again the same way (ADR 046): the learner's /do ("action"), the
    # partner acting on it ("response", ADR 039) or a /poke ("poke", ADR 037). None before 0027.
    reaction_cause: Mapped[str | None] = mapped_column(String(16))
    # ADR 049: said by the second partner of a group scene, not the partner. A reaction with cause
    # "partner" answers the other partner's line just before it.
    by_second: Mapped[bool] = mapped_column(Boolean, server_default=false(), nullable=False)
    in_reply_to_turn_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("turns.id", ondelete="CASCADE"), unique=True
    )
    error_code: Mapped[str | None] = mapped_column(String(64))
    # Provenance of assistant replies (FR-114).
    ai_provider: Mapped[str | None] = mapped_column(String(64))
    ai_model_id: Mapped[str | None] = mapped_column(String(200))
    ai_prompt_version: Mapped[str | None] = mapped_column(String(64))
    # M3 voice turns. Learner: original upload (immutable) and ASR provenance.
    audio_mime: Mapped[str | None] = mapped_column(String(32))
    audio_duration_ms: Mapped[int | None] = mapped_column(Integer)
    asr_provider: Mapped[str | None] = mapped_column(String(64))
    asr_model_id: Mapped[str | None] = mapped_column(String(200))
    # Learner: current pipeline step while processing; which stage a failure happened in.
    stage: Mapped[str | None] = mapped_column(String(16))
    error_stage: Mapped[str | None] = mapped_column(String(16))
    # Assistant: synthesized audio for exactly ``ai_text`` and its TTS provenance.
    ai_audio_status: Mapped[str | None] = mapped_column(String(16))
    ai_audio_mime: Mapped[str | None] = mapped_column(String(32))
    ai_audio_error_code: Mapped[str | None] = mapped_column(String(64))
    tts_provider: Mapped[str | None] = mapped_column(String(64))
    tts_model_id: Mapped[str | None] = mapped_column(String(200))
    tts_voice: Mapped[str | None] = mapped_column(String(64))
    tts_voice_label: Mapped[str | None] = mapped_column(String(200))
    tts_credit: Mapped[str | None] = mapped_column(String(200))
    # Assistant: the learner spoke over the reply (barge-in, ADR 005 slice 3). Set once.
    # ``ai_heard_chunks``: sentences that had started playing; NULL = the whole reply was heard.
    ai_interrupted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_heard_chunks: Mapped[int | None] = mapped_column(Integer)
    # Assistant: the learner's transcript revision this reply answered (ADR 016).
    ai_answered_revision_no: Mapped[int | None] = mapped_column(Integer)
    # Assistant: an English translation of ``ai_text``, made when the learner asked (ADR 028).
    ai_translation: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))


class ReplyChunk(_Timestamps, Base):
    """One sentence of a streamed assistant reply and its synthesized audio (ADR 005).

    The assistant turn's ``ai_text`` is the concatenation of its chunk texts in ``seq`` order.
    Chunks belong to the assistant turn and are deleted with it.
    """

    __tablename__ = "reply_chunks"
    __table_args__ = (
        UniqueConstraint("turn_id", "seq"),
        CheckConstraint("seq >= 0", name="seq"),
        CheckConstraint("audio_status IN ('pending', 'ready', 'failed')", name="audio_status"),
        CheckConstraint("audio_status <> 'ready' OR audio_key IS NOT NULL", name="ready_has_audio"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    turn_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("turns.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    audio_status: Mapped[str] = mapped_column(String(16), nullable=False)
    audio_key: Mapped[str | None] = mapped_column(Text)
    audio_mime: Mapped[str | None] = mapped_column(String(32))
    audio_duration_ms: Mapped[int | None] = mapped_column(Integer)


class TranscriptRevision(Base):
    """Immutable learner text versions (TDD §4.2). Edits and reverts add a revision (M4);
    confirming sets ``confirmed_at`` on the current one."""

    __tablename__ = "transcript_revisions"
    __table_args__ = (
        UniqueConstraint("turn_id", "revision_no"),
        CheckConstraint("revision_no >= 1", name="revision_no"),
        CheckConstraint("actor IN ('asr', 'learner')", name="actor"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    turn_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("turns.id", ondelete="CASCADE"), nullable=False
    )
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    actor: Mapped[str] = mapped_column(String(16), nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SceneStateRow(Base):
    """One version of a session's scene (ADR 009). Immutable; the highest version is current.

    Version 0 is the starting scene (no source turn); the manager completes it once if the learner
    described the scene, with where the characters are (ADR 022). Each later version records
    what the scene manager did after one AI reply: the tool calls it made, whether the server
    accepted each, and the resulting state (``app.domain.scenes.SceneState`` as JSON). The learner's
    answer to an offer to go somewhere is added to the version that made the offer (ADR 023).
    """

    __tablename__ = "scene_states"
    __table_args__ = (
        UniqueConstraint("session_id", "version", name="uq_scene_states_session_version"),
        UniqueConstraint("session_id", "source_turn_id", name="uq_scene_states_session_source_turn"),
        CheckConstraint("version >= 0", name="version"),
        CheckConstraint("(version = 0) = (source_turn_id IS NULL)", name="source"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    # The AI reply after which the manager made this version (null for version 0).
    source_turn_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("turns.id", ondelete="CASCADE")
    )
    state: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    calls: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    provider: Mapped[str | None] = mapped_column(String(64))
    model_id: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SessionObjectivesRow(Base):
    """A session's objectives (ADR 011), if the learner asked for them.

    Created ``pending`` with the session; the ``generate_objectives`` job fills it once, from the
    model (``source='model'``) or, if that fails, from templates (``source='template'``). Never
    changed after that. Which objectives were met is part of the scene state.
    """

    __tablename__ = "session_objectives"
    __table_args__ = (
        CheckConstraint("state IN ('pending', 'ready')", name="state"),
        CheckConstraint("source IN ('model', 'template')", name="source"),
        CheckConstraint("(state = 'ready') = (source IS NOT NULL)", name="ready_source"),
    )

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True
    )
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    source: Mapped[str | None] = mapped_column(String(16))
    # [{"id": "o1", "text": "..."}] (``app.domain.objectives.Objective``); empty while pending.
    items: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    provider: Mapped[str | None] = mapped_column(String(64))
    model_id: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AnalysisRun(Base):
    """One analysis of an exact transcript revision (TDD §4.1–4.3). Immutable once written.

    A run is shown as current only if ``revision_no`` equals the turn's current revision and
    ``state == "completed"``. ``superseded``: the revision had already been replaced when the
    analysis finished, so its result was never activated (it is not stored).
    """

    __tablename__ = "analysis_runs"
    __table_args__ = (
        CheckConstraint("scope IN ('turn', 'session')", name="scope"),
        CheckConstraint(_in("state", ANALYSIS_RUN_STATES), name="state"),
        CheckConstraint(
            "(scope = 'turn') = (turn_id IS NOT NULL AND revision_no IS NOT NULL)", name="turn_target"
        ),
        CheckConstraint("(state = 'completed') = (result_json IS NOT NULL)", name="result"),
        CheckConstraint("(scope = 'session') = (source_snapshot_hash IS NOT NULL)", name="snapshot"),
        Index(
            "uq_analysis_runs_turn_revision_role",
            "turn_id",
            "revision_no",
            "model_role",
            unique=True,
            postgresql_where=text("scope = 'turn'"),
        ),
        Index("ix_analysis_runs_session", "session_id", "created_at"),
        Index(
            "ix_analysis_runs_session_snapshot",
            "session_id",
            "model_role",
            "source_snapshot_hash",
            postgresql_where=text("scope = 'session'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    turn_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("turns.id", ondelete="CASCADE")
    )
    revision_no: Mapped[int | None] = mapped_column(Integer)
    model_role: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str] = mapped_column(String(200), nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    schema_version: Mapped[str | None] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    # none_as_null: a missing result is SQL NULL (the CHECK constraint), not JSON null.
    result_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    # Dictionary release the lexical candidates (and any references) came from (M6).
    dictionary_version: Mapped[str | None] = mapped_column(String(64))
    # Session summaries (M8, TDD §6.3): hash of the inputs the summary was made from. A summary
    # is shown only while the session's current inputs hash to the same value.
    source_snapshot_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class FeedbackItem(Base):
    """One verified (or withheld) finding of a completed analysis run (M6, TDD §4.1, §6).

    Immutable. ``[start_cp, end_cp)`` are code-point offsets into the exact revision text of the
    run. TDD §4.1's 1:1 ``lexical_assessments`` table is folded into the nullable lexical
    columns, which are set exactly for ``loanword_usage`` items.
    """

    __tablename__ = "feedback_items"
    __table_args__ = (
        CheckConstraint(_in("category", FEEDBACK_CATEGORIES), name="category"),
        CheckConstraint(_in("disposition", FEEDBACK_DISPOSITIONS), name="disposition"),
        CheckConstraint(_in("verification_state", VERIFICATION_STATES), name="verification_state"),
        CheckConstraint(
            "(start_cp IS NULL) = (end_cp IS NULL) "
            "AND (start_cp IS NULL OR (start_cp >= 0 AND start_cp < end_cp))",
            name="span",
        ),
        CheckConstraint("lexical_kind IS NULL OR " + _in("lexical_kind", LEXICAL_KINDS), name="lexical_kind"),
        CheckConstraint(
            "usage_status IS NULL OR " + _in("usage_status", LEXICAL_USAGE_STATUSES), name="usage_status"
        ),
        UniqueConstraint("analysis_run_id", "item_key"),
        Index("ix_feedback_items_turn_category", "source_turn_id", "category"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    analysis_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analysis_runs.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_turn_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("turns.id", ondelete="CASCADE"), nullable=False
    )
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    item_key: Mapped[str] = mapped_column(String(64), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    disposition: Mapped[str] = mapped_column(String(16), nullable=False)
    verification_state: Mapped[str] = mapped_column(String(16), nullable=False)
    start_cp: Mapped[int | None] = mapped_column(Integer)
    end_cp: Mapped[int | None] = mapped_column(Integer)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    suggestion: Mapped[str | None] = mapped_column(Text)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    lexical_kind: Mapped[str | None] = mapped_column(String(32))
    usage_status: Mapped[str | None] = mapped_column(String(32))
    # Responsiveness items: the partner's unanswered question, as heard (ADR 008).
    partner_question: Mapped[str | None] = mapped_column(Text)
    dictionary_refs: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    verification_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Job(_Timestamps, Base):
    """Durable PostgreSQL work queue (TDD §5.2). Lanes keep analysis from starving voice."""

    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint(_in("state", JOB_STATES), name="state"),
        CheckConstraint(_in("lane", JOB_LANES), name="lane"),
        Index("ix_jobs_claim", "lane", "state", "priority", "run_after"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    lane: Mapped[str] = mapped_column(String(16), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    state: Mapped[str] = mapped_column(String(16), server_default="queued", nullable=False)
    priority: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, server_default="0", nullable=False)
    max_attempts: Mapped[int] = mapped_column(Integer, server_default="3", nullable=False)
    run_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_owner: Mapped[str | None] = mapped_column(String(100))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProviderUsageEvent(Base):
    """Per-call telemetry (FR-116). Never stores prompts, transcripts or keys."""

    __tablename__ = "provider_usage_events"
    __table_args__ = (
        CheckConstraint("status IN ('ok', 'error')", name="status"),
        Index("ix_provider_usage_session_stage", "session_id", "stage", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE")
    )
    turn_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("turns.id", ondelete="CASCADE")
    )
    stage: Mapped[str] = mapped_column(String(32), nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str] = mapped_column(String(200), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    usage_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    cost_estimate_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    status: Mapped[str] = mapped_column(String(8), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    request_id: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class StudyList(Base):
    """A learner's list of words (or, later, grammar patterns) to study (ADR 032)."""

    __tablename__ = "study_lists"
    __table_args__ = (
        CheckConstraint(_in("kind", STUDY_KINDS), name="kind"),
        UniqueConstraint("owner_user_id", "kind", "name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class StudyItem(Base):
    """One word in a list, as the dictionary gave it when saved, with its FSRS card.

    ``source_*`` say where it came from; deleting that session clears them (FR-100)."""

    __tablename__ = "study_items"
    __table_args__ = (
        CheckConstraint(_in("kind", STUDY_KINDS), name="kind"),
        UniqueConstraint("list_id", "entry_id", "sense_index"),
        Index("ix_study_items_owner_due", "owner_user_id", "due_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    list_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("study_lists.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="vocabulary")
    entry_id: Mapped[str] = mapped_column(String(64), nullable=False)
    sense_index: Mapped[int] = mapped_column(Integer, nullable=False)
    expression: Mapped[str] = mapped_column(Text, nullable=False)
    reading: Mapped[str] = mapped_column(Text, nullable=False)
    meaning: Mapped[str] = mapped_column(Text, nullable=False)
    dictionary_version: Mapped[str] = mapped_column(String(64), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    source_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="SET NULL")
    )
    source_turn_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("turns.id", ondelete="SET NULL")
    )
    source_sentence: Mapped[str | None] = mapped_column(Text)
    card: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reviews: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    lapses: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class StudyReview(Base):
    """One review of an item (FR-090): kept as history; ``client_review_id`` makes a retry safe."""

    __tablename__ = "study_reviews"
    __table_args__ = (
        CheckConstraint(_in("rating", STUDY_RATINGS), name="rating"),
        CheckConstraint(_in("source", STUDY_REVIEW_SOURCES), name="source"),
        UniqueConstraint("owner_user_id", "client_review_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("study_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    client_review_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    rating: Mapped[str] = mapped_column(String(8), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    due_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # ``conversation``: counted from a grammar goal used in a session (ADR 035).
    source: Mapped[str] = mapped_column(String(16), server_default="study", nullable=False)
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="SET NULL")
    )


class StudyDrill(Base):
    """One grammar exercise for a saved grammar point, and the learner's answer to it (ADR 033).

    Written by the analysis model and checked by the server before it is shown. ``verdict`` is set
    once: ``exact`` when the answer matched a model answer, else the model's judgement.
    ``learner_verdict`` is the learner's overruling of it, if any."""

    __tablename__ = "study_drills"
    __table_args__ = (
        CheckConstraint(_in("kind", DRILL_KINDS), name="kind"),
        CheckConstraint(f"verdict IS NULL OR {_in('verdict', DRILL_VERDICTS)}", name="verdict"),
        CheckConstraint(
            f"verdict_source IS NULL OR {_in('verdict_source', DRILL_VERDICT_SOURCES)}", name="verdict_source"
        ),
        CheckConstraint(
            "learner_verdict IS NULL OR learner_verdict IN ('correct', 'incorrect')", name="learner_verdict"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("study_items.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    point_id: Mapped[str] = mapped_column(String(64), nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    translation: Mapped[str] = mapped_column(Text, nullable=False)
    hint: Mapped[str] = mapped_column(Text, nullable=False)
    answers: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    checked_by_detector: Mapped[bool] = mapped_column(Boolean, nullable=False)
    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    learner_answer: Mapped[str | None] = mapped_column(Text)
    verdict: Mapped[str | None] = mapped_column(String(16))
    verdict_source: Mapped[str | None] = mapped_column(String(8))
    feedback: Mapped[str | None] = mapped_column(Text)
    corrected: Mapped[str | None] = mapped_column(Text)
    judge_model_id: Mapped[str | None] = mapped_column(String(128))
    judge_prompt_version: Mapped[str | None] = mapped_column(String(64))
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    learner_verdict: Mapped[str | None] = mapped_column(String(16))


class StudySuggestions(Base):
    """What the analysis model suggested studying after a session (ADR 032), checked against
    the dictionary. Made once when the session ends; the learner may ask again."""

    __tablename__ = "study_suggestions"
    __table_args__ = (CheckConstraint(_in("state", SUGGESTION_STATES), name="state"),)

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    # [{"entry_id", "sense_index", "expression", "reading", "meaning", "reason", ...}]
    items: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    provider: Mapped[str | None] = mapped_column(String(64))
    model_id: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    dropped: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StoryReview(Base):
    """The analysis model's review of a storytelling session (ADR 036): the learner's story told
    again, and tips whose quotes the server found in what they said. ``story`` is the learner's
    lines as reviewed, so an edit afterwards shows the review as out of date."""

    __tablename__ = "story_reviews"
    __table_args__ = (CheckConstraint(_in("state", STORY_REVIEW_STATES), name="state"),)

    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    story: Mapped[str | None] = mapped_column(Text)
    polished: Mapped[str | None] = mapped_column(Text)
    # [{"kind", "tip", "quote", "better", "turn_id"}]
    tips: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    dropped: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    provider: Mapped[str | None] = mapped_column(String(64))
    model_id: Mapped[str | None] = mapped_column(String(200))
    prompt_version: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


MEMORY_KINDS = ("exchange", "learner")


class MemoryItem(Base):
    """An embedded line for the partner's memory (ADR 041), made from one learner turn.

    ``exchange``: the learner's text and the partner's reply, recalled later in the same session
    once it has left the history budget. ``learner``: the learner's text alone, recalled in their
    later sessions by partners who know them. Made from the revision ``revision_no``; one made
    from an older revision is never recalled (it is replaced in the background). Deleted with the
    turn, session or user.
    """

    __tablename__ = "memory_items"
    __table_args__ = (
        UniqueConstraint("turn_id", "kind"),
        CheckConstraint(_in("kind", MEMORY_KINDS), name="kind"),
        Index("ix_memory_items_owner_kind_created", "owner_user_id", "kind", text("created_at DESC")),
        Index("ix_memory_items_session", "session_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    turn_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("turns.id", ondelete="CASCADE"), nullable=False
    )
    revision_no: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    model_id: Mapped[str] = mapped_column(String(200), nullable=False)
    embedding: Mapped[list[float]] = mapped_column(ARRAY(REAL), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
