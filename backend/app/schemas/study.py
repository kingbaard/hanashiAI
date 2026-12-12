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
    kind: StudyKind
    entry_id: str = Field(description="A JMdict entry ID, or for grammar a catalogue point ID.")
    sense_index: int = Field(description="The dictionary sense; 1 for a grammar point.")
    expression: str = Field(description="The word, or a grammar point's Japanese label.")
    reading: str = Field(description="Hiragana; empty for a grammar point.")
    ruby: list[Ruby]
    meaning: str = Field(
        description="The saved dictionary sense's glosses, as the dictionary gave them; for a grammar "
        "point, its label and explanation from the catalogue."
    )
    note: str | None
    source_sentence: str | None = Field(description="Where it came from; cleared if that session is deleted.")
    source_session_id: uuid.UUID | None
    due_at: datetime
    reviews: int
    lapses: int


class StudyItems(BaseModel):
    items: list[StudyItemOut]


class StudyItemCreate(BaseModel):
    """A dictionary sense for a vocabulary list; a catalogue point (``entry_id`` its ID,
    ``sense_index`` 1) for a grammar list."""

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
    kind: StudyKind
    entry_id: str
    sense_index: int
    expression: str
    reading: str
    ruby: list[Ruby]
    meaning: str = Field(description="From the dictionary or the grammar catalogue, not from the model.")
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


class GrammarPointOut(BaseModel):
    id: str
    label: str
    label_ja: str
    explanation: str
    example: str
    example_en: str
    checkable: bool = Field(
        description="Whether the rule-based detector can tell that a sentence uses this point; "
        "drills for these points are checked before they are shown."
    )


class GrammarPoints(BaseModel):
    catalog_version: str
    items: list[GrammarPointOut]


DrillKind = Literal["fill_blank", "use_pattern"]
Verdict = Literal["correct", "incorrect", "unsure"]


class DrillOut(BaseModel):
    """A grammar exercise. Model answers are shown only once it has been answered."""

    id: uuid.UUID
    item_id: uuid.UUID
    kind: DrillKind
    point: GrammarPointOut
    prompt: str = Field(
        description="fill_blank: a Japanese sentence with one ＿＿ to fill; use_pattern: what to say."
    )
    translation: str | None = Field(description="fill_blank only: the sentence's meaning.")
    hint: str
    model_id: str
    is_fixture: bool
    learner_answer: str | None
    verdict: Verdict | None
    verdict_source: Literal["exact", "model"] | None = Field(
        description="exact: the answer matched a model answer; model: judged by the analysis model."
    )
    feedback: str | None
    corrected: str | None
    answers: list[str] | None = Field(description="Model answers, once answered.")
    learner_verdict: Literal["correct", "incorrect"] | None = Field(
        description="The learner's own call, overruling the verdict."
    )


class DrillAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    answer: str = Field(min_length=1, max_length=200)


class DrillOverrule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: Literal["correct", "incorrect"] | None = Field(description="None takes the overruling back.")
