"""Token annotations for a turn's exact text (M5; FR-031, FR-075).

Computed on request rather than stored (TDD §4.1 lists ``token_annotations``): tokenizing a
reply takes about a millisecond, and computing from the requested revision means annotations
can never point into an outdated transcript (ADR 006).
"""

from __future__ import annotations

import asyncio
import uuid
from importlib.metadata import version

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import TranscriptRevision, User
from app.schemas.dictionary import Ruby, TurnTokens, Word, WordComponent
from app.services.errors import NotFound
from app.services.transcripts import TranscriptNotEditable
from app.services.turns import _owned_turn
from app.text.tokens import words

TOKENIZER = f"sudachipy {version('sudachipy')} / sudachidict_core {version('sudachidict_core')} (mode C)"


class UnknownRevision(NotFound):
    code = "unknown_revision"


async def turn_tokens(
    db: AsyncSession, owner: User, turn_id: uuid.UUID, *, revision_no: int | None
) -> TurnTokens:
    turn = await _owned_turn(db, owner, turn_id)
    if turn.speaker == "assistant":
        if not turn.ai_text:
            raise TranscriptNotEditable("this reply has no text yet")
        text, number = turn.ai_text, None
        current = True
    else:
        if turn.current_revision_no is None:
            raise TranscriptNotEditable("this turn has no transcript yet")
        number = revision_no or turn.current_revision_no
        found = await db.scalar(
            select(TranscriptRevision.text).where(
                TranscriptRevision.turn_id == turn.id, TranscriptRevision.revision_no == number
            )
        )
        if found is None:
            raise UnknownRevision(f"revision {number} does not exist")
        text, current = found, number == turn.current_revision_no
    result = await asyncio.to_thread(words, text)
    return TurnTokens(
        turn_id=turn.id,
        revision_no=number,
        current=current,
        text=text,
        tokenizer=TOKENIZER,
        words=[
            Word(
                start_cp=w.start_cp,
                end_cp=w.end_cp,
                surface=w.surface,
                lemma=w.lemma,
                reading=w.reading,
                pos=list(w.pos),
                lookup=w.lookup,
                ruby=[Ruby(text=r.text, reading=r.reading) for r in w.ruby],
                components=[
                    WordComponent(surface=s, lemma=lemma, reading=reading)
                    for s, lemma, reading in (w.parts[0].components if len(w.parts) == 1 else ())
                ],
            )
            for w in result
        ],
    )
