"""Conversation summary read model (M8; PRD FR-040–043, FR-120; TDD §6.3)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.providers.types import Category

SummaryState = Literal["not_ended", "pending", "stale", "completed", "failed"]


class FindingRef(BaseModel):
    """One verified finding of a reply's current analysis (``item_id`` is ``FeedbackItemOut.id``)."""

    turn_id: uuid.UUID
    revision_no: int
    item_id: uuid.UUID


class CategoryCount(BaseModel):
    """Verified findings of one category, each traceable to its reply (FR-042). Computed by the
    server from accepted findings, not by the summarizer."""

    category: Category
    corrections: list[FindingRef]
    suggestions: list[FindingRef]
    uncertain: list[FindingRef]


class SummaryStrength(BaseModel):
    text: str
    turn_ids: list[uuid.UUID] = Field(description="Learner replies the summarizer cited (checked).")


class SummaryProvenance(BaseModel):
    provider: str
    model_id: str
    prompt_version: str | None
    schema_version: str | None
    is_fixture: bool
    generated_at: datetime


class SessionSummary(BaseModel):
    """The conversation summary for the session's **current** replies and analyses.

    ``state``: ``not_ended`` (summaries are made after the session ends, FR-120); ``pending``
    (being made); ``stale`` (an earlier summary exists but a reply or its analysis has changed
    since; it is not returned, and a new one is on its way); ``completed``; ``failed``. Content is
    returned only when ``completed``. ``unanalyzed_turn_ids`` are replies whose analysis was not
    ready when the summary was made: the summary says nothing about their accuracy.
    """

    session_id: uuid.UUID
    state: SummaryState
    recap: str | None
    topics: list[str]
    strengths: list[SummaryStrength]
    counts: list[CategoryCount]
    practice: list[Category] = Field(
        max_length=3,
        description="At most three categories, ranked by verified corrections then suggestions.",
    )
    replies: int = Field(description="Learner replies the summary covers.")
    unanalyzed_turn_ids: list[uuid.UUID]
    provenance: SummaryProvenance | None
    error_code: str | None


def empty_summary(session_id: uuid.UUID, state: SummaryState, **fields: object) -> SessionSummary:
    """A summary without content (not ended, pending, stale or failed)."""
    base: dict[str, object] = {
        "session_id": session_id,
        "state": state,
        "recap": None,
        "topics": [],
        "strengths": [],
        "counts": [],
        "practice": [],
        "replies": 0,
        "unanalyzed_turn_ids": [],
        "provenance": None,
        "error_code": None,
    }
    return SessionSummary.model_validate(base | fields)
