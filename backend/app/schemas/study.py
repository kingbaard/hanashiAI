"""Study lists, flashcard review and post-session suggestions (ADR 032; FR-053, FR-090)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.dictionary import Ruby

StudyKind = Literal["vocabulary", "grammar"]
Rating = Literal["again", "hard", "good", "easy"]


class StudyListOut(BaseModel):
    id: uuid.UUID
    name: str
    kind: StudyKind
    total: int
    due: int = Field(description="Reviewed before and due now.")
    new: int = Field(description="Never reviewed; due at once.")


class StudyLists(BaseModel):
    items: list[StudyListOut]


class StudyListCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    kind: StudyKind = "vocabulary"


class StudyListRename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)


class StudyItemOut(BaseModel):
    id: uuid.UUID
    list_id: uuid.UUID
    entry_id: str
    sense_index: int
    expression: str
    reading: str
    ruby: list[Ruby]
    meaning: str = Field(description="The saved dictionary sense's glosses, as the dictionary gave them.")
    note: str | None
    source_sentence: str | None = Field(description="Where it came from; cleared if that session is deleted.")
    source_session_id: uuid.UUID | None
    due_at: datetime
    reviews: int
    lapses: int


class StudyItems(BaseModel):
    items: list[StudyItemOut]


class StudyItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    list_id: uuid.UUID
    entry_id: str = Field(min_length=1, max_length=64)
    sense_index: int = Field(ge=1)
    source_turn_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=240)


class Intervals(BaseModel):
    """Seconds until the card is due again after each rating."""

    again: int
    hard: int
    good: int
    easy: int


class ReviewCard(BaseModel):
    item: StudyItemOut
    intervals: Intervals


class ReviewQueue(BaseModel):
    items: list[ReviewCard] = Field(description="Due now, longest overdue first; new words last.")
    due_total: int


class ReviewAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rating: Rating
    client_review_id: uuid.UUID = Field(description="Repeating a review with the same ID changes nothing.")


class SuggestedStudyItem(BaseModel):
    entry_id: str
    sense_index: int
    expression: str
    reading: str
    ruby: list[Ruby]
    meaning: str = Field(description="From the dictionary, not from the model.")
    reason: str = Field(description="Why the model suggests it; a suggestion, not a verdict.")
    source_turn_id: uuid.UUID | None
    source_sentence: str | None
    saved_in: list[uuid.UUID] = Field(description="The learner's lists that already have this sense.")


class StudySuggestionsOut(BaseModel):
    state: Literal["none", "pending", "ready", "failed"]
    items: list[SuggestedStudyItem]
    dropped: int = Field(
        description="Words the model proposed that were not in the session or the dictionary."
    )
    model_id: str | None
    prompt_version: str | None
    is_fixture: bool
