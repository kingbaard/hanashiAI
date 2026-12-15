"""Transcript revisions and revision-aware analysis (M4; FR-020–023, FR-114; TDD §4.2–4.3).

A learner turn keeps its untouched ASR text (``turns.raw_asr_text``) and immutable revisions.
Editing or reverting adds revision n+1; confirming marks the current revision without adding
one. Every change is conditional on ``expected_revision_no`` (409 otherwise), so concurrent
edits cannot overwrite each other. Analysis belongs to one exact revision and is current only
while that revision is.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AnalysisRun, ConversationSession, TranscriptRevision, User
from app.db.models import Turn as TurnRow
from app.schemas.turns import Transcript, TranscriptUpdate
from app.schemas.turns import TranscriptRevision as RevisionView
from app.services import memory
from app.services.errors import DomainError
from app.services.turns import _owned_session, _owned_turn, enqueue_analysis, is_confirmed

ANALYSIS_ROLE = "analysis"


class RevisionConflict(DomainError):
    code = "revision_conflict"
    status_code = 409


class TranscriptNotEditable(DomainError):
    code = "transcript_not_editable"
    status_code = 409


class UnknownRevision(DomainError):
    code = "unknown_revision"
    status_code = 422


async def _revisions(db: AsyncSession, turn_id: uuid.UUID) -> list[TranscriptRevision]:
    rows = await db.scalars(
        select(TranscriptRevision)
        .where(TranscriptRevision.turn_id == turn_id)
        .order_by(TranscriptRevision.revision_no)
    )
    return list(rows.all())


def _view(turn: TurnRow, revisions: list[TranscriptRevision]) -> Transcript:
    current = next(r for r in revisions if r.revision_no == turn.current_revision_no)
    return Transcript(
        turn_id=turn.id,
        original_text=turn.raw_asr_text,
        current_revision_no=current.revision_no,
        confirmed=is_confirmed(current),
        revisions=[
            RevisionView(
                revision_no=r.revision_no,
                text=r.text,
                actor=r.actor,  # CHECK constraint: 'asr' or 'learner'
                confirmed_at=r.confirmed_at,
                created_at=r.created_at,
            )
            for r in revisions
        ],
    )


def _learner_with_text(turn: TurnRow) -> None:
    if turn.speaker != "learner":
        raise TranscriptNotEditable("only learner turns have a transcript")
    if turn.current_revision_no is None:
        raise TranscriptNotEditable("this turn has no transcript yet")


async def get_transcript(db: AsyncSession, owner: User, turn_id: uuid.UUID) -> Transcript:
    turn = await _owned_turn(db, owner, turn_id)
    _learner_with_text(turn)
    return _view(turn, await _revisions(db, turn.id))


async def update_transcript(
    db: AsyncSession, owner: User, turn_id: uuid.UUID, body: TranscriptUpdate, *, max_attempts: int
) -> Transcript:
    """Edit, confirm or revert in one transaction (TDD §4.3).

    Locks the session, then the turn (the same order as submissions, retries and barge-in).
    Text that does not change the current text (an edit to the same words, or reverting to
    identical text) only confirms it: no duplicate revision, no re-analysis.
    """
    found = await _owned_turn(db, owner, turn_id)
    await _owned_session(db, owner, found.session_id, for_update=True)
    turn = await db.get(TurnRow, found.id, with_for_update=True, populate_existing=True)
    try:
        if turn is None:
            raise TranscriptNotEditable("this turn has no transcript")
        _learner_with_text(turn)
        if body.expected_revision_no != turn.current_revision_no:
            raise RevisionConflict(
                f"the transcript is at revision {turn.current_revision_no}, not "
                f"{body.expected_revision_no}; reload it and try again"
            )
        revisions = await _revisions(db, turn.id)
        current = next(r for r in revisions if r.revision_no == turn.current_revision_no)
        if body.action == "edit":
            new_text = body.text
        elif body.action == "revert":
            target = next((r for r in revisions if r.revision_no == body.revert_to_revision_no), None)
            if target is None:
                raise UnknownRevision(f"revision {body.revert_to_revision_no} does not exist")
            new_text = target.text
        else:
            new_text = None

        now = datetime.now(UTC)
        if new_text is None or new_text == current.text:
            if current.confirmed_at is None:
                current.confirmed_at = now
        else:
            number = current.revision_no + 1
            db.add(
                TranscriptRevision(
                    turn_id=turn.id, revision_no=number, text=new_text, actor="learner", confirmed_at=now
                )
            )
            turn.current_revision_no = number
            # Findings of the old revision stop being current through the revision pointer;
            # the generation tells session-level views (M8) that their inputs changed.
            await db.execute(
                update(ConversationSession)
                .where(ConversationSession.id == turn.session_id)
                .values(analysis_generation=ConversationSession.analysis_generation + 1)
            )
            await enqueue_analysis(db, turn.id, number, max_attempts=max_attempts)
            # Memory made from the old text stops being recalled at once (revision check). If the
            # turn has memory, or its embedding was queued (it may be running now and will drop
            # its stale write), the new text is embedded in its place (ADR 041).
            if await memory.was_embedded(db, turn.id):
                await memory.enqueue_embed(db, turn.id, number, max_attempts=max_attempts)
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return _view(turn, await _revisions(db, turn.id))


async def current_analysis(db: AsyncSession, turn: TurnRow) -> AnalysisRun | None:
    """The analysis run that may be shown as current for a learner turn: the one for its current
    revision (completed or failed). Runs for earlier revisions are kept for provenance but
    never returned, so a late result for an old revision cannot replace newer findings."""
    if turn.current_revision_no is None:
        return None
    return await db.scalar(
        select(AnalysisRun).where(
            AnalysisRun.scope == "turn",
            AnalysisRun.turn_id == turn.id,
            AnalysisRun.revision_no == turn.current_revision_no,
            AnalysisRun.model_role == ANALYSIS_ROLE,
            AnalysisRun.state.in_(("completed", "failed")),
        )
    )
