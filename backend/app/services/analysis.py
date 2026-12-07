"""Reading a turn's current reply analysis (M6; TDD §4.2, §6.1, §8)."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AnalysisRun, FeedbackItem, TranscriptRevision, User
from app.providers.fake import PROVIDER as FAKE_PROVIDER
from app.schemas.analysis import AnalysisProvenance, Assessments, FeedbackItemOut, TurnAnalysis
from app.services.transcripts import ANALYSIS_ROLE, current_analysis
from app.services.turns import _owned_turn


def _item(row: FeedbackItem) -> FeedbackItemOut:
    return FeedbackItemOut.model_validate(
        {
            "id": row.id,
            "key": row.item_key,
            "category": row.category,
            "disposition": row.disposition,
            "verification_state": row.verification_state,
            "start_cp": row.start_cp,
            "end_cp": row.end_cp,
            "original_text": row.original_text,
            "suggestion": row.suggestion,
            "explanation": row.explanation,
            "lexical_kind": row.lexical_kind,
            "usage_status": row.usage_status,
            "dictionary_refs": row.dictionary_refs,
            "partner_question": row.partner_question,
            "verification_note": row.verification_note,
        }
    )


async def turn_analysis(db: AsyncSession, owner: User, turn_id: uuid.UUID) -> TurnAnalysis:
    """Only the current revision's analysis is ever returned (never stale feedback, AGENTS.md)."""
    turn = await _owned_turn(db, owner, turn_id)
    empty = TurnAnalysis(
        turn_id=turn.id,
        revision_no=turn.current_revision_no,
        state="not_applicable",
        text=None,
        assessments=None,
        items=[],
        withheld=[],
        provenance=None,
        error_code=None,
    )
    if turn.speaker != "learner" or turn.current_revision_no is None:
        return empty
    text = await db.scalar(
        select(TranscriptRevision.text).where(
            TranscriptRevision.turn_id == turn.id,
            TranscriptRevision.revision_no == turn.current_revision_no,
        )
    )
    run = await current_analysis(db, turn)
    if run is None:
        earlier = await db.scalar(
            select(AnalysisRun.id)
            .where(
                AnalysisRun.scope == "turn",
                AnalysisRun.turn_id == turn.id,
                AnalysisRun.model_role == ANALYSIS_ROLE,
                AnalysisRun.revision_no < turn.current_revision_no,
                AnalysisRun.state == "completed",
            )
            .limit(1)
        )
        return empty.model_copy(update={"state": "stale" if earlier else "pending", "text": text})

    provenance = AnalysisProvenance(
        provider=run.provider,
        model_id=run.model_id,
        prompt_version=run.prompt_version,
        schema_version=run.schema_version,
        dictionary_version=run.dictionary_version,
        is_fixture=run.provider == FAKE_PROVIDER,
        analyzed_at=run.created_at,
    )
    if run.state == "failed":
        return empty.model_copy(
            update={"state": "failed", "text": text, "provenance": provenance, "error_code": run.error_code}
        )
    rows = (
        await db.scalars(
            select(FeedbackItem).where(FeedbackItem.analysis_run_id == run.id).order_by(FeedbackItem.position)
        )
    ).all()
    items = [_item(r) for r in rows]
    return empty.model_copy(
        update={
            "state": "completed",
            "text": text,
            "assessments": Assessments.from_stored(run.result_json),
            "items": [i for i in items if i.verification_state == "accepted"],
            "withheld": [i for i in items if i.verification_state != "accepted"],
            "provenance": provenance,
        }
    )
