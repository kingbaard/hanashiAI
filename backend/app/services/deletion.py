"""Session deletion with tracked audio purge (M8; PRD FR-100; TDD §4.1, §9).

``DELETE /sessions/{id}`` marks the session ``deleting`` in one transaction: from then on every
owner-scoped read treats it as missing (404), and no job does further work for it. A durable
``purge_session`` job then:

1. cancels the session's queued jobs and waits (retrying later) while any of them is running;
2. in one transaction, moves every audio object key of the session (learner recordings, whole
   reply audio and each streamed sentence's audio, ADR 005) into ``sessions.purge_audio_keys``
   and deletes the turns with everything derived from them (revisions, analyses, findings,
   chunks, telemetry) and the session's summaries;
3. deletes each audio object (a missing object counts as deleted), then the session row.

Each step can be repeated after a crash or a storage error, so a transient failure cannot leave
audio behind silently: the job retries, and a session still ``deleting`` with keys listed is
the pending purge an administrator can see. Backups are outside this (see README, Data).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import ColumnElement, String, and_, cast, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AnalysisRun, ConversationSession, Job, ProviderUsageEvent, ReplyChunk, User
from app.db.models import Turn as TurnRow
from app.jobs.queue import enqueue
from app.services import study
from app.services.turns import _owned_session

KIND_PURGE_SESSION = "purge_session"
# Storage errors and waiting for in-flight jobs are retried with backoff (capped at 60 s).
PURGE_MAX_ATTEMPTS = 10


class PurgeBusy(Exception):
    """A job of the session is still running; the purge tries again later."""


async def delete_session(db: AsyncSession, owner: User, session_id: uuid.UUID) -> None:
    session = await _owned_session(db, owner, session_id, for_update=True)
    session.status = "deleting"
    session.deletion_requested_at = datetime.now(UTC)
    await enqueue(
        db,
        kind=KIND_PURGE_SESSION,
        lane="analysis",
        dedupe_key=f"{KIND_PURGE_SESSION}:{session.id}",
        payload={"session_id": str(session.id)},
        max_attempts=PURGE_MAX_ATTEMPTS,
        priority=20,
    )
    await db.commit()


def _session_jobs(session_id: uuid.UUID) -> ColumnElement[bool]:
    """Jobs that work on the session or one of its turns (the purge itself excluded)."""
    turn_ids = select(cast(TurnRow.id, String)).where(TurnRow.session_id == session_id)
    return and_(
        Job.kind != KIND_PURGE_SESSION,
        or_(
            Job.payload_json["session_id"].astext == str(session_id),
            Job.payload_json["turn_id"].astext.in_(turn_ids),
        ),
    )


async def stop_session_jobs(db: AsyncSession, session_id: uuid.UUID) -> int:
    """Cancel the session's queued jobs; return how many are still running. Commits."""
    await db.execute(
        update(Job)
        .where(_session_jobs(session_id), Job.state == "queued")
        .values(state="failed", last_error="session_deleted", finished_at=func.now())
    )
    running = await db.scalar(
        select(func.count()).select_from(Job).where(_session_jobs(session_id), Job.state == "running")
    )
    await db.commit()
    return int(running or 0)


async def detach_content(db: AsyncSession, session_id: uuid.UUID) -> list[str] | None:
    """Step 2: record the audio keys to purge and delete the session's content. Returns the keys
    still to delete, or None if the session is gone or not being deleted. Commits."""
    session = await db.get(ConversationSession, session_id, with_for_update=True)
    if session is None or session.status != "deleting":
        await db.commit()
        return None
    turn_ids = select(TurnRow.id).where(TurnRow.session_id == session_id)
    # Locking the turns waits for any writer still storing an audio key on them.
    turns = (await db.execute(turn_ids.with_for_update())).scalars().all()
    keys = list(session.purge_audio_keys)
    if turns:
        rows = await db.execute(
            select(TurnRow.audio_key, TurnRow.ai_audio_key).where(TurnRow.session_id == session_id)
        )
        chunk_keys = await db.scalars(
            select(ReplyChunk.audio_key).where(ReplyChunk.turn_id.in_(turn_ids)).with_for_update()
        )
        for key in [k for row in rows for k in row] + list(chunk_keys):
            if key and key not in keys:
                keys.append(key)
        session.purge_audio_keys = keys
        await db.flush()
    # Saved words keep the word but lose the sentence they came from (FR-100, ADR 032).
    await study.forget_session(db, session_id)
    # Turns cascade to revisions, chunks, turn analyses, findings and per-turn telemetry.
    await db.execute(delete(TurnRow).where(TurnRow.session_id == session_id))
    await db.execute(delete(AnalysisRun).where(AnalysisRun.session_id == session_id))
    await db.execute(delete(ProviderUsageEvent).where(ProviderUsageEvent.session_id == session_id))
    await db.commit()
    return keys


async def finish(db: AsyncSession, session_id: uuid.UUID) -> None:
    """Step 3, after every listed object was deleted: remove the session row. Commits."""
    await db.execute(
        delete(ConversationSession).where(
            ConversationSession.id == session_id, ConversationSession.status == "deleting"
        )
    )
    await db.commit()
