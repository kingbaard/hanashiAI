"""Dictionary lookups and turn token annotations (M5; FR-031, FR-050–052, FR-070–076)."""

from __future__ import annotations

import uuid
from typing import Literal

from pydantic import BaseModel, Field

from app.providers.types import DictionaryCandidate, DictionaryEntry, DictionaryProvenance


class DictionaryLookup(BaseModel):
    """Entries for a clicked word. Several candidates means the word is ambiguous out of context
    (はし: 橋, 箸, 端 …); the order is a ranking, not a decision about which one was meant."""

    surface: str
    lemma: str | None
    reading: str | None
    candidates: list[DictionaryCandidate] = Field(description="Empty: no entry (explicit not-found).")
    ambiguous: bool = Field(description="More than one candidate: the choice is tentative.")
    provenance: DictionaryProvenance


class DictionarySearch(BaseModel):
    query: str
    language: Literal["ja", "en"]
    candidates: list[DictionaryCandidate]
    provenance: DictionaryProvenance


class DictionaryEntryOut(BaseModel):
    entry: DictionaryEntry
    provenance: DictionaryProvenance


class Ruby(BaseModel):
    text: str
    reading: str | None = Field(description="Hiragana over kanji; null for kana and symbols.")


class WordComponent(BaseModel):
    surface: str
    lemma: str
    reading: str


class Word(BaseModel):
    """A clickable unit of text: a content word with any inflecting auxiliaries (食べました),
    as found by the tokenizer. Not a claim that it is one dictionary entry."""

    start_cp: int = Field(ge=0, description="Unicode code-point offset (inclusive) into `text`.")
    end_cp: int = Field(ge=0, description="Unicode code-point offset (exclusive) into `text`.")
    surface: str
    lemma: str = Field(description="Dictionary form of the first part (食べる for 食べました).")
    reading: str = Field(description="Hiragana; empty when the tokenizer has none.")
    pos: list[str] = Field(description="Tokenizer part of speech (Sudachi, Japanese labels).")
    lookup: bool = Field(description="Worth looking up (false for punctuation, symbols, spaces).")
    ruby: list[Ruby] = Field(description="Furigana segments; their texts join to `surface`.")
    components: list[WordComponent] = Field(
        description="Shorter units of a long compound, to look up when it has no entry."
    )


class TurnTokens(BaseModel):
    """Annotations for exactly one text: a learner turn's transcript revision or an AI reply."""

    turn_id: uuid.UUID
    revision_no: int | None = Field(description="Learner turns: the transcript revision annotated.")
    current: bool = Field(description="False when a newer transcript revision exists.")
    text: str
    words: list[Word]
    tokenizer: str = Field(description="Tokenizer and dictionary version used.")
