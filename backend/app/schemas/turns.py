"""Conversation turns (FR-010–014, FR-114), audio and polling progress."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.dictionary import Ruby

MAX_TURN_TEXT_CHARS = 500

TurnStatus = Literal["queued", "processing", "completed", "failed"]
TurnStage = Literal["transcribing", "replying"]
ErrorStage = Literal["asr", "conversation", "tts"]
AudioStatus = Literal["pending", "ready", "failed"]


class TextTurnCreate(BaseModel):
    """Typed learner turn (development/demo text mode; voice turns use multipart upload)."""

    model_config = ConfigDict(extra="forbid")

    client_turn_id: uuid.UUID = Field(description="Stable per turn; reuse it when retrying.")
    text: str = Field(min_length=1, max_length=MAX_TURN_TEXT_CHARS)

    @field_validator("text")
    @classmethod
    def _strip(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text must not be blank")
        return value


class TurnError(BaseModel):
    code: str
    message: str
    stage: ErrorStage | None


class ModelInfo(BaseModel):
    provider: str
    model_id: str
    prompt_version: str | None


class TurnAudio(BaseModel):
    """Learner: the original recording. Assistant: synthesized speech for exactly ``text``."""

    status: AudioStatus
    url: str | None = Field(description="Same-origin, owner-checked URL; null until ready.")
    mime_type: str | None
    duration_ms: int | None
    voice: str | None
    credit: str | None = Field(description="Attribution required by the voice's terms (show it).")
    model: ModelInfo | None
    error: TurnError | None


class Interruption(BaseModel):
    """The learner spoke over this reply (barge-in, ADR 005). ``heard_text`` is the part that
    had started playing; only it is conversation history for the next reply."""

    heard_chunks: int | None = Field(
        description="Sentences that had started playing; null when the whole reply was heard."
    )
    heard_text: str


class InterruptRequest(BaseModel):
    """Sent by the browser when the learner starts speaking over a reply."""

    model_config = ConfigDict(extra="forbid")

    heard_chunks: int | None = Field(
        default=None,
        ge=0,
        le=1000,
        description=(
            "How many of the reply's sentences had started playing. Null when a whole-reply "
            "audio file was playing (treated as fully heard)."
        ),
    )


class RegenerateRequest(BaseModel):
    """A new reply from the partner: to a corrected turn (ADR 016), or another try (ADR 043)."""

    model_config = ConfigDict(extra="forbid")

    expected_revision_no: int = Field(
        ge=1, description="The current revision the client saw; a different one is a 409 conflict."
    )
    reply_id: uuid.UUID | None = Field(
        default=None,
        description=(
            "The reply to replace, even if the text is unchanged (ADR 043). If it is no longer the"
            " turn's reply, nothing changes. Omitted: only after a correction (ADR 016)."
        ),
    )
    discard_later: bool = Field(
        default=False,
        description=(
            "Also allowed for an earlier turn: everything said after it is deleted first, and the"
            " conversation goes on from there (ADR 044)."
        ),
    )


class Turn(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    sequence_no: int
    speaker: Literal["learner", "assistant"]
    status: TurnStatus
    stage: TurnStage | None
    input_mode: Literal["text", "voice"] | None
    text: str | None
    revision_no: int | None
    original_text: str | None = Field(
        description="Voice learner turns: the untouched speech-recognition transcript (FR-020)."
    )
    confirmed: bool | None = Field(
        description=(
            "Learner turns: whether the learner confirmed the current text (typed or edited text "
            "counts as confirmed). Null while there is no text yet, and for assistant turns."
        )
    )
    in_reply_to_turn_id: uuid.UUID | None
    answered_text: str | None = Field(
        description=(
            "Assistant turns: the learner's words as they were when this reply was written. "
            "Differs from the learner turn's `text` if they corrected it since (ADR 016)."
        )
    )
    error: TurnError | None
    model: ModelInfo | None
    asr: ModelInfo | None
    audio: TurnAudio | None
    interruption: Interruption | None = Field(description="Assistant turns the learner spoke over.")
    retryable: bool
    by_second: bool = Field(
        default=False, description="Said by the second partner of a group scene (ADR 049), not the partner."
    )
    created_at: datetime


class PartnerNext(BaseModel):
    """Whether the other partner answers a partner's line (ADR 049): ``thinking`` while they
    decide, ``turn`` with their line (follow it like a reaction), ``none`` if they let it pass,
    the learner spoke first, or there is one partner."""

    state: Literal["thinking", "turn", "none"]
    turn_id: uuid.UUID | None = None
    poll_after_ms: int | None = None


class TurnList(BaseModel):
    items: list[Turn]


class ReplyChunk(BaseModel):
    """One spoken sentence of a streamed reply (ADR 005). Its audio can be played as soon as
    it is ready, before the rest of the reply; ``reply.text`` contains every chunk's text."""

    reply_id: uuid.UUID
    seq: int = Field(ge=0, description="Playback order within the reply, from 0.")
    text: str
    status: Literal["ready", "failed"]
    url: str | None = Field(description="Same-origin, owner-checked audio URL when ready.")
    duration_ms: int | None


class TurnEvents(BaseModel):
    """Polling view of one learner turn: its state and the AI reply, which may still be
    streaming (``reply.status == "processing"``) with the sentences spoken so far."""

    turn: Turn
    reply: Turn | None
    chunks: list[ReplyChunk] = Field(
        default_factory=list, description="Sentences of ``reply`` whose audio is ready or failed, in order."
    )
    done: bool
    poll_after_ms: int | None


TranscriptAction = Literal["edit", "confirm", "revert"]


class TranscriptUpdate(BaseModel):
    """Edit, confirm or revert a learner turn's transcript (FR-020–023, TDD §4.3)."""

    model_config = ConfigDict(extra="forbid")

    action: TranscriptAction
    expected_revision_no: int = Field(
        ge=1, description="The current revision the client saw; a different one is a 409 conflict."
    )
    text: str | None = Field(
        default=None,
        min_length=1,
        max_length=MAX_TURN_TEXT_CHARS,
        description="`edit` only: what the learner actually said.",
    )
    revert_to_revision_no: int | None = Field(
        default=None, ge=1, description="`revert` only: the earlier revision whose text to restore."
    )

    @field_validator("text")
    @classmethod
    def _strip(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("text must not be blank")
        return value

    @model_validator(mode="after")
    def _fields_match_action(self) -> TranscriptUpdate:
        if (self.text is not None) != (self.action == "edit"):
            raise ValueError("text is required for edit and not allowed otherwise")
        if (self.revert_to_revision_no is not None) != (self.action == "revert"):
            raise ValueError("revert_to_revision_no is required for revert and not allowed otherwise")
        return self


class TranscriptRevision(BaseModel):
    revision_no: int
    text: str
    actor: Literal["asr", "learner"] = Field(description="Who produced this text.")
    confirmed_at: datetime | None
    created_at: datetime


class Transcript(BaseModel):
    """A learner turn's original transcript and every revision (immutable, FR-022)."""

    turn_id: uuid.UUID
    original_text: str | None = Field(description="Voice turns: the untouched ASR transcript.")
    current_revision_no: int
    confirmed: bool
    revisions: list[TranscriptRevision] = Field(description="Oldest first.")


class ReplyTranslation(BaseModel):
    """An English translation of an AI reply, made when the learner asked (ADR 028)."""

    text: str = Field(description="The reply in English; group replies keep one line per speaker.")
    language: Literal["en"] = "en"
    model_id: str
    prompt_version: str | None = None
    generated_at: datetime


class SuggestionRequest(BaseModel):
    """/suggest (empty) or /say (``want_to_say``), ADR 029."""

    model_config = ConfigDict(extra="forbid")

    want_to_say: str | None = Field(
        default=None, max_length=200, description="What the learner wants to say, in any language."
    )


class SuggestedLine(BaseModel):
    ja: str
    en: str
    ruby: list[Ruby] = Field(description="Furigana for ``ja``; the texts join to it.")


class Suggestions(BaseModel):
    """Things the learner could say now. Help only: not stored, not counted, not analysed."""

    items: list[SuggestedLine]
    model_id: str
    prompt_version: str | None = None
