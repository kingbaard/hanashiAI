"""Reply analysis as the browser sees it (M6; FR-032–034, FR-039, FR-064–067, TDD §6)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.providers.types import (
    Category,
    DictionaryRef,
    Disposition,
    LexicalKind,
    LexicalUsageStatus,
    VerificationState,
)

AnalysisState = Literal["pending", "completed", "failed", "stale", "not_applicable"]


class CategoryStatus(BaseModel):
    status: Literal["ok", "issues_found", "uncertain", "not_assessed"]
    rationale: str


class Assessments(BaseModel):
    """Independent assessments: correct grammar can coexist with a naturalness suggestion."""

    # ``register`` shadows a BaseModel attribute; stored as ``register_`` (as in providers.types).
    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    grammar: CategoryStatus
    naturalness: CategoryStatus
    register_: CategoryStatus = Field(alias="register")
    loanword_usage: CategoryStatus
    responsiveness: CategoryStatus = Field(
        description="Whether the reply answers what the partner just asked (ADR 008); "
        "`not_assessed` for the first reply and for analyses made before this check."
    )

    @classmethod
    def from_stored(cls, result: Mapping[str, Any] | None) -> Assessments:
        """Stored per-category results; analyses from before ADR 008 lack responsiveness."""
        return cls.model_validate(
            {"responsiveness": {"status": "not_assessed", "rationale": "Not checked."}, **(result or {})}
        )


class FeedbackItemOut(BaseModel):
    id: uuid.UUID
    key: str = Field(description="Stable within the run, e.g. grammar-1.")
    category: Category
    disposition: Disposition
    verification_state: VerificationState
    start_cp: int | None = Field(description="Code-point offset into `text`, inclusive.")
    end_cp: int | None = Field(description="Code-point offset into `text`, exclusive.")
    original_text: str
    suggestion: str | None
    explanation: str
    lexical_kind: LexicalKind | None
    usage_status: LexicalUsageStatus | None
    dictionary_refs: list[DictionaryRef] = Field(
        description="Only entries and senses the dictionary actually returned for this text."
    )
    partner_question: str | None = Field(
        description="Responsiveness items: the partner's question the reply did not answer, as heard."
    )
    verification_note: str | None = Field(description="Why the server withheld or adjusted the item.")


class AnalysisProvenance(BaseModel):
    provider: str
    model_id: str
    prompt_version: str | None
    schema_version: str | None
    dictionary_version: str | None
    is_fixture: bool = Field(description="The fake analyzer: test data, not a language model.")
    analyzed_at: datetime


class TurnAnalysis(BaseModel):
    """Analysis of a learner turn's **current** transcript revision only.

    ``pending``: not analyzed yet. ``stale``: the transcript changed since the last analysis;
    the old findings no longer apply and are not returned, the new revision is being analyzed.
    ``failed``: analysis failed (the conversation is unaffected). ``not_applicable``: AI replies
    and turns without text.
    """

    turn_id: uuid.UUID
    revision_no: int | None
    state: AnalysisState
    text: str | None = Field(description="The exact text the offsets refer to.")
    assessments: Assessments | None
    items: list[FeedbackItemOut] = Field(description="Verified findings (accepted), in order.")
    withheld: list[FeedbackItemOut] = Field(
        description="Points the analyzer or verification did not support; not learner mistakes."
    )
    provenance: AnalysisProvenance | None
    error_code: str | None
