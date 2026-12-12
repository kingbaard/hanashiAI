"""AI-written conversation titles for the session list.

A title is generated in the background (analysis lane, never on the reply path) once the session
has ``TITLE_AFTER_REPLIES`` completed AI replies, again after ``RETITLE_AFTER_TURNS`` turns, when
there is more to name, and once more when the session ends, from the whole conversation. It is a
label, not feedback: it is not invalidated by transcript edits, and a session without one is shown
by its scenario. Each title records the number of turns it was made from; a job made from fewer
turns never replaces a newer title.
"""

from __future__ import annotations

import uuid
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ConversationSession
from app.db.models import Turn as TurnRow
from app.jobs.queue import enqueue
from app.providers.types import TitleTurn
from app.services.turns import current_revision, heard_text

KIND_TITLE_SESSION = "title_session"
# A first title after this many completed AI replies: enough to know the topic.
TITLE_AFTER_REPLIES = 2
# A more specific title once this many turns (learner and AI together) are completed.
RETITLE_AFTER_TURNS = 10
# Bounds on what is sent: the topic is set early, and titles need no long context.
MAX_TITLE_TURNS = 30
MAX_TURN_CHARS = 300
# Ahead of queued reply analyses (priority 0): a title is one short request.
TITLE_PRIORITY = 5

TitleReason = Literal["early", "later", "final"]


def title_dedupe_key(session_id: uuid.UUID, reason: TitleReason) -> str:
    return f"{KIND_TITLE_SESSION}:{session_id}:{reason}"


async def enqueue_title(
    db: AsyncSession, session_id: uuid.UUID, reason: TitleReason, *, max_attempts: int
) -> None:
    """Queue a title job (at most one per session and reason). Does not commit."""
    await enqueue(
        db,
        kind=KIND_TITLE_SESSION,
        lane="analysis",
        dedupe_key=title_dedupe_key(session_id, reason),
        payload={"session_id": str(session_id), "reason": reason},
        max_attempts=max_attempts,
        priority=TITLE_PRIORITY,
    )


async def after_reply(db: AsyncSession, session: ConversationSession, *, max_attempts: int) -> None:
    """Call when an AI reply has just been completed (before commit): queues the first title once
    the session has enough replies, and a new one once it has enough turns."""
    made_from = session.title_source_turns or 0
    if made_from >= RETITLE_AFTER_TURNS:
        return
    counts = await db.execute(
        select(TurnRow.speaker, func.count())
        .where(TurnRow.session_id == session.id, TurnRow.status == "completed")
        .group_by(TurnRow.speaker)
    )
    completed = {speaker: n for speaker, n in counts.all()}
    if sum(completed.values()) >= RETITLE_AFTER_TURNS:
        await enqueue_title(db, session.id, "later", max_attempts=max_attempts)
    elif session.title is None and completed.get("assistant", 0) >= TITLE_AFTER_REPLIES:
        await enqueue_title(db, session.id, "early", max_attempts=max_attempts)


async def on_end(db: AsyncSession, session: ConversationSession, *, max_attempts: int) -> None:
    """Call when the session ends (before commit): a final title from the whole conversation, if
    the learner said anything."""
    said = await db.scalar(
        select(func.count())
        .select_from(TurnRow)
        .where(
            TurnRow.session_id == session.id,
            TurnRow.speaker == "learner",
            TurnRow.status == "completed",
        )
    )
    if said:
        await enqueue_title(db, session.id, "final", max_attempts=max_attempts)


def _clip(text: str) -> str:
    return text if len(text) <= MAX_TURN_CHARS else text[:MAX_TURN_CHARS] + "…"


async def load_turns(db: AsyncSession, session_id: uuid.UUID) -> list[TitleTurn]:
    """The conversation as the learner had it (current learner revisions, AI replies as far as
    they were heard), first ``MAX_TITLE_TURNS`` turns."""
    turns: list[TitleTurn] = []
    rows = await db.scalars(
        select(TurnRow).where(TurnRow.session_id == session_id).order_by(TurnRow.sequence_no)
    )
    for turn in rows.all():
        if len(turns) >= MAX_TITLE_TURNS:
            break
        if turn.speaker == "learner":
            if turn.status != "completed":
                continue
            revision = await current_revision(db, turn)
            if revision is not None and revision.text.strip():
                turns.append(TitleTurn(speaker="learner", text=_clip(revision.text)))
        elif turn.status == "completed" or turn.ai_interrupted_at is not None:
            text = await heard_text(db, turn)
            if text:
                turns.append(TitleTurn(speaker="assistant", text=_clip(text)))
    return turns
