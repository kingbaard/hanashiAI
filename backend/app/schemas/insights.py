"""Session-wide views behind the analysis workspace tabs (M7; FR-030, FR-042, FR-050, FR-060–061)."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field

from app.providers.types import DictionaryCandidate, DictionaryProvenance
from app.schemas.analysis import TurnAnalysis


class SessionAnalyses(BaseModel):
    """The current-revision analysis of every learner reply, in conversation order."""

    session_id: uuid.UUID
    replies: list[TurnAnalysis] = Field(
        description="One per learner turn that has a transcript; same rules as getTurnAnalysis."
    )


class Occurrence(BaseModel):
    """Where something occurs: a span of one learner reply's current transcript revision."""

    turn_id: uuid.UUID
    revision_no: int = Field(description="The revision the offsets refer to.")
    start_cp: int = Field(ge=0, description="Unicode code-point offset (inclusive).")
    end_cp: int = Field(ge=0, description="Unicode code-point offset (exclusive).")
    surface: str


class VocabularyItem(BaseModel):
    lemma: str = Field(description="Dictionary form from the tokenizer (食べる for 食べました).")
    reading: str = Field(description="Hiragana of the first occurrence; empty when unknown.")
    pos: list[str] = Field(description="Tokenizer part of speech of the first occurrence.")
    occurrences: list[Occurrence]
    entry: DictionaryCandidate | None = Field(
        description="First dictionary candidate, or null when the dictionary has no entry "
        "(which does not mean the word is wrong)."
    )
    other_candidates: int = Field(
        ge=0, description="Further candidates: more than zero means the choice shown is tentative."
    )


class SessionVocabulary(BaseModel):
    session_id: uuid.UUID
    tokenizer: str
    items: list[VocabularyItem] = Field(description="Content words of the learner's replies, by first use.")
    provenance: DictionaryProvenance


class GrammarPatternUse(BaseModel):
    id: str = Field(description="Stable pattern id, e.g. masu-past.")
    label: str
    label_ja: str
    explanation: str
    occurrences: list[Occurrence]


class SessionGrammar(BaseModel):
    session_id: uuid.UUID
    tokenizer: str
    detector: str = Field(description="Version of the rule-based pattern detector.")
    patterns: list[GrammarPatternUse] = Field(
        description="Constructions found in the learner's replies by fixed rules. Use is not a "
        "judgement of correctness: grammar findings come from the reply analysis."
    )
