"""Session-wide data for the analysis workspace (M7): every reply's analysis, vocabulary and
grammar constructions, each pointing back at exact spans of current transcript revisions.

Vocabulary and grammar are computed on request from the current revisions, like turn tokens
(ADR 006): they can never point into an outdated transcript. Only learner replies are included.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.grammar_patterns import PATTERNS, find_patterns
from app.db.models import TranscriptRevision, User
from app.db.models import Turn as TurnRow
from app.providers.protocols import DictionaryProvider
from app.schemas.insights import (
    GrammarPatternUse,
    Occurrence,
    SessionAnalyses,
    SessionGrammar,
    SessionVocabulary,
    VocabularyItem,
)
from app.services.analysis import turn_analysis
from app.services.text_annotations import TOKENIZER
from app.services.turns import _owned_session
from app.text.tokens import morphemes, words

GRAMMAR_DETECTOR = "grammar-patterns-2"  # 2: after passive/causative endings too
# Parts of speech listed as vocabulary (Sudachi level 1); particles, auxiliaries, affixes,
# symbols and pronouns are left out.
VOCABULARY_POS = {"名詞", "動詞", "形容詞", "形状詞", "副詞", "連体詞", "接続詞", "感動詞"}


@dataclass(frozen=True)
class _Reply:
    turn_id: uuid.UUID
    revision_no: int
    text: str


async def _replies(db: AsyncSession, owner: User, session_id: uuid.UUID) -> list[_Reply]:
    session = await _owned_session(db, owner, session_id)
    rows = await db.execute(
        select(TurnRow.id, TurnRow.current_revision_no, TranscriptRevision.text)
        .join(
            TranscriptRevision,
            (TranscriptRevision.turn_id == TurnRow.id)
            & (TranscriptRevision.revision_no == TurnRow.current_revision_no),
        )
        .where(TurnRow.session_id == session.id, TurnRow.speaker == "learner")
        .order_by(TurnRow.sequence_no)
    )
    # The join on the current revision means revision_no is set; the check is for the type.
    return [
        _Reply(turn_id, revision_no, text)
        for turn_id, revision_no, text in rows.all()
        if revision_no is not None
    ]


async def session_analyses(db: AsyncSession, owner: User, session_id: uuid.UUID) -> SessionAnalyses:
    replies = await _replies(db, owner, session_id)
    return SessionAnalyses(
        session_id=session_id,
        replies=[await turn_analysis(db, owner, r.turn_id) for r in replies],
    )


def _vocabulary(replies: list[_Reply], dictionary: DictionaryProvider) -> list[VocabularyItem]:
    found: dict[tuple[str, str], tuple[list[Occurrence], str, list[str], str]] = {}
    for reply in replies:
        for w in words(reply.text):
            if not w.lookup or not w.pos or w.pos[0] not in VOCABULARY_POS:
                continue
            key = (w.lemma, w.pos[0])
            occurrence = Occurrence(
                turn_id=reply.turn_id,
                revision_no=reply.revision_no,
                start_cp=w.start_cp,
                end_cp=w.end_cp,
                surface=w.surface,
            )
            if key in found:
                found[key][0].append(occurrence)
            else:
                # The reading of the dictionary form is only known when the word is uninflected.
                head = w.parts[0]
                reading = head.reading if head.surface == w.lemma else ""
                found[key] = ([occurrence], reading, list(w.pos), w.surface)
    items = []
    for (lemma, _pos), (occurrences, reading, pos, surface) in found.items():
        candidates = dictionary.lookup(surface=surface, lemma=lemma, reading=reading or None)
        items.append(
            VocabularyItem(
                lemma=lemma,
                reading=reading or (candidates[0].reading if candidates else ""),
                pos=pos,
                occurrences=occurrences,
                entry=candidates[0] if candidates else None,
                other_candidates=max(0, len(candidates) - 1),
            )
        )
    return items


async def session_vocabulary(
    db: AsyncSession, owner: User, session_id: uuid.UUID, dictionary: DictionaryProvider
) -> SessionVocabulary:
    replies = await _replies(db, owner, session_id)
    items = await asyncio.to_thread(_vocabulary, replies, dictionary)
    return SessionVocabulary(
        session_id=session_id, tokenizer=TOKENIZER, items=items, provenance=dictionary.get_version()
    )


def _grammar(replies: list[_Reply]) -> list[GrammarPatternUse]:
    uses: dict[str, list[Occurrence]] = {}
    for reply in replies:
        for match in find_patterns(morphemes(reply.text)):
            uses.setdefault(match.pattern.id, []).append(
                Occurrence(
                    turn_id=reply.turn_id,
                    revision_no=reply.revision_no,
                    start_cp=match.start_cp,
                    end_cp=match.end_cp,
                    surface=match.surface,
                )
            )
    return [
        GrammarPatternUse(
            id=p.id, label=p.label, label_ja=p.label_ja, explanation=p.explanation, occurrences=uses[p.id]
        )
        for p in PATTERNS
        if p.id in uses
    ]


async def session_grammar(db: AsyncSession, owner: User, session_id: uuid.UUID) -> SessionGrammar:
    replies = await _replies(db, owner, session_id)
    patterns = await asyncio.to_thread(_grammar, replies)
    return SessionGrammar(
        session_id=session_id, tokenizer=TOKENIZER, detector=GRAMMAR_DETECTOR, patterns=patterns
    )
