"""JSON export of one session (M8; PRD FR-102, AT-15; TDD §9).

Keeps apart what the learner said (the untouched ASR text and every transcript revision, with
who made it), what the AI partner replied, and what the analyzer suggested (every analysis run
of every revision, with its model and dictionary provenance). ``current`` marks the revision and
the runs the app shows now; nothing else in the export is presented as current feedback.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.providers.types import DictionaryProvenance
from app.schemas.analysis import Assessments, FeedbackItemOut
from app.schemas.scenes import SessionObjectives
from app.schemas.sessions import Session

EXPORT_FORMAT: Literal["hanashi.session-export"] = "hanashi.session-export"
EXPORT_FORMAT_VERSION: Literal[1] = 1


class ExportAnalysisRun(BaseModel):
    id: uuid.UUID
    state: Literal["completed", "failed", "superseded"] = Field(
        description="superseded: the revision was replaced before the analysis finished; no result kept."
    )
    current: bool = Field(description="The analysis the app shows for the current revision.")
    provider: str
    model_id: str
    prompt_version: str | None
    schema_version: str | None
    dictionary_version: str | None
    is_fixture: bool = Field(description="The fake analyzer: test data, not a language model.")
    created_at: datetime
    error_code: str | None
    assessments: Assessments | None
    findings: list[FeedbackItemOut] = Field(description="AI suggestions that passed verification.")
    withheld: list[FeedbackItemOut] = Field(description="AI output withheld by verification; not mistakes.")


class ExportRevision(BaseModel):
    revision_no: int
    text: str
    actor: Literal["asr", "learner"] = Field(description="asr: the speech recognizer; learner: an edit.")
    created_at: datetime
    confirmed_at: datetime | None
    current: bool
    analyses: list[ExportAnalysisRun]


class ExportRecording(BaseModel):
    mime_type: str | None
    duration_ms: int | None
    included: Literal[False] = Field(False, description="Audio is not part of the JSON export.")


class ExportLearnerTurn(BaseModel):
    input_mode: Literal["text", "voice"] | None
    raw_asr_text: str | None = Field(description="Speech recognizer output, never edited.")
    asr_provider: str | None
    asr_model_id: str | None
    recording: ExportRecording | None
    current_revision_no: int | None
    revisions: list[ExportRevision]


class ExportSpeech(BaseModel):
    provider: str | None
    model_id: str | None
    voice: str | None
    voice_label: str | None
    credit: str | None


class ExportAssistantTurn(BaseModel):
    in_reply_to_turn_id: uuid.UUID | None
    text: str | None
    heard_text: str | None = Field(description="What was played before the learner interrupted, if so.")
    interrupted_at: datetime | None
    provider: str | None
    model_id: str | None
    prompt_version: str | None
    speech: ExportSpeech | None


class ExportTurn(BaseModel):
    id: uuid.UUID
    sequence_no: int
    speaker: Literal["learner", "assistant"]
    status: str
    created_at: datetime
    learner: ExportLearnerTurn | None
    assistant: ExportAssistantTurn | None


class ExportSummary(BaseModel):
    id: uuid.UUID
    state: Literal["completed", "failed", "superseded"]
    current: bool = Field(description="Made from the session's current replies and analyses.")
    source_snapshot_hash: str
    provider: str
    model_id: str
    prompt_version: str | None
    schema_version: str | None
    is_fixture: bool
    created_at: datetime
    error_code: str | None
    content: dict[str, object] | None = Field(
        description="Recap, topics and cited strengths (AI-written), and server-computed counts."
    )


class ExportSceneVersion(BaseModel):
    """One version of the scene (ADR 009): version 0 is the starting scene; each later one is
    what the scene manager recorded after an AI reply, with its tool calls and whether the
    server accepted each."""

    version: int
    source_turn_id: uuid.UUID | None
    state: dict[str, object]
    calls: list[dict[str, object]]
    provider: str | None
    model_id: str | None
    prompt_version: str | None
    is_fixture: bool
    created_at: datetime


class SessionExport(BaseModel):
    format: Literal["hanashi.session-export"] = EXPORT_FORMAT
    format_version: Literal[1] = EXPORT_FORMAT_VERSION
    exported_at: datetime
    session: Session
    scenario_title: str | None
    turns: list[ExportTurn]
    summaries: list[ExportSummary]
    scene_versions: list[ExportSceneVersion] = Field(default_factory=list)
    objectives: SessionObjectives | None = Field(
        default=None, description="The session's objectives and which were met (ADR 011)."
    )
    dictionary: DictionaryProvenance = Field(description="Dictionary release in use at export time.")
    notes: list[str]
