"""The story review after a storytelling session (ADR 036)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field


class StoryTipOut(BaseModel):
    kind: Literal["connecting", "tense", "order", "detail", "ending", "other"]
    tip: str
    quote: str = Field(description="The learner's exact words it is about; empty for the whole story.")
    better: str
    turn_id: uuid.UUID | None = Field(description="The learner turn the quote is from.")


class StoryReviewOut(BaseModel):
    """``waiting`` until the session ends; ``too_short`` if there was too little story to review.
    ``stale`` when the learner's lines have been edited since it was written."""

    state: Literal["waiting", "pending", "ready", "failed", "too_short"]
    topic: str | None
    story: list[str] = Field(description="The learner's lines, in order, as they read now.")
    polished: str | None = Field(description="The story told again by the analysis model: one good version.")
    tips: list[StoryTipOut]
    dropped: int = Field(description="Tips left out because their quote is not in what the learner said.")
    stale: bool
    model_id: str | None
    prompt_version: str | None
    is_fixture: bool
