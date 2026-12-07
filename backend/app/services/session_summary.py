"""Conversation summaries (M8; PRD FR-040–043, FR-024, FR-120; TDD §6.3).

A summary is made from one **snapshot** of the session: every learner reply's current revision
and the analysis run of that revision (if any). The snapshot's hash is stored with the summary,
and a summary is shown only while the session's current snapshot has the same hash. Editing a
reply, or an analysis finishing or failing, changes the hash, so an outdated summary can never be
shown as current; a refresh is queued when the change happens (session end, analysis stored).

The summarizer only writes prose (recap, topics, strengths citing replies). Counts and practice
priorities are computed here from accepted findings of current analyses, so every count is
traceable to exact findings (FR-042). Cited reply labels are checked; unknown ones are dropped.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AnalysisRun, ConversationSession, FeedbackItem, Job, TranscriptRevision, User
from app.db.models import Turn as TurnRow
from app.jobs.queue import enqueue, requeue
from app.providers.fake import PROVIDER as FAKE_PROVIDER
from app.providers.types import (
    CATEGORIES,
    Category,
    SessionAnalysisInput,
    SessionAnalysisOutput,
    SummaryFinding,
    SummaryTurn,
)
from app.schemas.summary import (
    CategoryCount,
    FindingRef,
    SessionSummary,
    SummaryProvenance,
    SummaryStrength,
    empty_summary,
)
from app.services.transcripts import ANALYSIS_ROLE
from app.services.turns import _owned_session, heard_text

SUMMARY_ROLE = "summary"
KIND_SUMMARIZE_SESSION = "summarize_session"
SNAPSHOT_VERSION = 1
_LABEL = re.compile(r"^\s*R?\s*(\d{1,4})\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class ReplyState:
    turn_id: uuid.UUID
    label: str  # "R1", "R2" … in conversation order
    revision_no: int
    text: str
    run_id: uuid.UUID | None  # analysis run of the current revision (completed or failed)
    run_state: str | None


@dataclass(frozen=True)
class Snapshot:
    session_id: uuid.UUID
    replies: tuple[ReplyState, ...]
    hash: str

    def by_label(self) -> dict[str, ReplyState]:
        return {r.label: r for r in self.replies}


async def load_snapshot(db: AsyncSession, session: ConversationSession) -> Snapshot:
    """The current inputs of the session's summary. Learner turns without text are left out."""
    run = (
        select(AnalysisRun.id, AnalysisRun.turn_id, AnalysisRun.revision_no, AnalysisRun.state)
        .where(
            AnalysisRun.scope == "turn",
            AnalysisRun.model_role == ANALYSIS_ROLE,
            AnalysisRun.state.in_(("completed", "failed")),
        )
        .subquery()
    )
    rows = await db.execute(
        select(TurnRow.id, TurnRow.current_revision_no, TranscriptRevision.text, run.c.id, run.c.state)
        .join(
            TranscriptRevision,
            (TranscriptRevision.turn_id == TurnRow.id)
            & (TranscriptRevision.revision_no == TurnRow.current_revision_no),
        )
        .outerjoin(run, (run.c.turn_id == TurnRow.id) & (run.c.revision_no == TurnRow.current_revision_no))
        .where(TurnRow.session_id == session.id, TurnRow.speaker == "learner")
        .order_by(TurnRow.sequence_no)
    )
    replies = tuple(
        ReplyState(turn_id, f"R{n}", revision_no, text, run_id, run_state)
        for n, (turn_id, revision_no, text, run_id, run_state) in enumerate(rows.all(), start=1)
        if revision_no is not None
    )
    material = {
        "v": SNAPSHOT_VERSION,
        "session": [str(session.id), session.scenario, session.register],
        "replies": [
            [str(r.turn_id), r.revision_no, str(r.run_id) if r.run_id else None, r.run_state] for r in replies
        ],
    }
    digest = hashlib.sha256(json.dumps(material, separators=(",", ":")).encode()).hexdigest()
    return Snapshot(session.id, replies, digest)


def summary_dedupe_key(session_id: uuid.UUID, snapshot_hash: str) -> str:
    return f"{KIND_SUMMARIZE_SESSION}:{session_id}:{snapshot_hash}"


async def enqueue_summary(
    db: AsyncSession, session: ConversationSession, *, max_attempts: int, snapshot: Snapshot | None = None
) -> None:
    """Queue a summary of the session's current snapshot (once per snapshot). Does not commit.

    Runs after reply analyses queued before it (lower priority), so ending a session with
    analyses outstanding produces one summary of their results rather than one per result.
    """
    snapshot = snapshot or await load_snapshot(db, session)
    await enqueue(
        db,
        kind=KIND_SUMMARIZE_SESSION,
        lane="analysis",
        dedupe_key=summary_dedupe_key(session.id, snapshot.hash),
        payload={"session_id": str(session.id), "snapshot_hash": snapshot.hash},
        max_attempts=max_attempts,
        priority=-10,
    )


async def accepted_findings(db: AsyncSession, snapshot: Snapshot) -> list[tuple[ReplyState, FeedbackItem]]:
    """Accepted findings of the snapshot's completed analyses, in reply and item order."""
    runs = {r.run_id: r for r in snapshot.replies if r.run_id and r.run_state == "completed"}
    if not runs:
        return []
    rows = await db.scalars(
        select(FeedbackItem)
        .where(FeedbackItem.analysis_run_id.in_(runs), FeedbackItem.verification_state == "accepted")
        .order_by(FeedbackItem.position)
    )
    found = [(runs[i.analysis_run_id], i) for i in rows.all()]
    order = {r.turn_id: n for n, r in enumerate(snapshot.replies)}
    return sorted(found, key=lambda f: order[f[0].turn_id])  # stable: keeps item order per reply


def counts(findings: list[tuple[ReplyState, FeedbackItem]]) -> tuple[list[dict[str, Any]], list[Category]]:
    """Per-category verified findings (FR-042) and at most three practice categories (FR-043),
    ranked by corrections, then suggestions, then catalogue order."""
    table: dict[str, dict[str, list[dict[str, Any]]]] = {
        c: {"corrections": [], "suggestions": [], "uncertain": []} for c in CATEGORIES
    }
    bucket = {"correction": "corrections", "suggestion": "suggestions", "uncertain": "uncertain"}
    for reply, item in findings:
        if item.disposition in bucket:
            table[item.category][bucket[item.disposition]].append(
                {"turn_id": str(reply.turn_id), "revision_no": reply.revision_no, "item_id": str(item.id)}
            )
    ranked = sorted(
        (c for c in CATEGORIES if table[c]["corrections"] or table[c]["suggestions"]),
        key=lambda c: (-len(table[c]["corrections"]), -len(table[c]["suggestions"]), CATEGORIES.index(c)),
    )
    return [{"category": c, **table[c]} for c in CATEGORIES], ranked[:3]


async def build_input(
    db: AsyncSession, session: ConversationSession, snapshot: Snapshot, *, explanation_language: str
) -> tuple[SessionAnalysisInput, list[tuple[ReplyState, FeedbackItem]]]:
    """The conversation as the learner had it: current learner revisions, and AI replies as far
    as they were heard."""
    labels = {r.turn_id: r for r in snapshot.replies}
    turns: list[SummaryTurn] = []
    for turn in (
        await db.scalars(
            select(TurnRow).where(TurnRow.session_id == session.id).order_by(TurnRow.sequence_no)
        )
    ).all():
        if turn.speaker == "learner":
            reply = labels.get(turn.id)
            if reply is not None:
                turns.append(SummaryTurn(speaker="learner", text=reply.text, label=reply.label))
        elif turn.status == "completed" or turn.ai_interrupted_at is not None:
            text = await heard_text(db, turn)
            if text:
                turns.append(
                    SummaryTurn(
                        speaker="assistant", text=text, interrupted=turn.ai_interrupted_at is not None
                    )
                )
    findings = await accepted_findings(db, snapshot)
    context = SessionAnalysisInput(
        session_id=str(session.id),
        scenario=session.scenario,
        target_register=session.register,
        turns=tuple(turns),
        accepted_findings=tuple(
            SummaryFinding(
                reply=reply.label,
                category=item.category,
                disposition=item.disposition,
                original_text=item.original_text,
                suggestion=item.suggestion,
                partner_question=item.partner_question,
            )
            for reply, item in findings
            if item.disposition != "correct"
        ),
        unanalyzed_replies=tuple(r.label for r in snapshot.replies if r.run_state != "completed"),
        explanation_language="ja" if explanation_language == "ja" else "en",
        speaking_style=session.speaking_style,
    )
    return context, findings


def verified_result(
    output: SessionAnalysisOutput, snapshot: Snapshot, findings: list[tuple[ReplyState, FeedbackItem]]
) -> dict[str, Any]:
    """The stored summary: the model's prose with checked citations, plus server-side counts."""
    replies = snapshot.by_label()
    dropped = 0
    strengths = []
    for point in output.strengths:
        cited: list[str] = []
        for label in point.replies:
            match = _LABEL.match(label)
            reply = replies.get(f"R{int(match.group(1))}") if match else None
            if reply is None:
                dropped += 1
            elif str(reply.turn_id) not in cited:
                cited.append(str(reply.turn_id))
        if cited:  # a strength must point at a reply of this session
            strengths.append({"text": point.text, "turn_ids": cited})
        else:
            dropped += 1
    table, practice = counts(findings)
    return {
        "recap": output.recap,
        "topics": list(output.topics),
        "strengths": strengths,
        "counts": table,
        "practice": practice,
        "replies": [
            {
                "turn_id": str(r.turn_id),
                "revision_no": r.revision_no,
                "analysis_run_id": str(r.run_id) if r.run_id else None,
                "analysis_state": r.run_state or "pending",
            }
            for r in snapshot.replies
        ],
        "dropped_citations": dropped,
    }


async def summary_run(db: AsyncSession, session_id: uuid.UUID, snapshot_hash: str) -> AnalysisRun | None:
    """The completed summary of this snapshot, else its latest failed attempt."""
    runs = (
        await db.scalars(
            select(AnalysisRun)
            .where(
                AnalysisRun.scope == "session",
                AnalysisRun.session_id == session_id,
                AnalysisRun.model_role == SUMMARY_ROLE,
                AnalysisRun.source_snapshot_hash == snapshot_hash,
                AnalysisRun.state.in_(("completed", "failed")),
            )
            .order_by(AnalysisRun.created_at.desc())
        )
    ).all()
    return next((r for r in runs if r.state == "completed"), runs[0] if runs else None)


async def _job_state(db: AsyncSession, session_id: uuid.UUID, snapshot_hash: str) -> str | None:
    return await db.scalar(
        select(Job.state).where(Job.dedupe_key == summary_dedupe_key(session_id, snapshot_hash))
    )


def _view(session_id: uuid.UUID, run: AnalysisRun) -> SessionSummary:
    provenance = SummaryProvenance(
        provider=run.provider,
        model_id=run.model_id,
        prompt_version=run.prompt_version,
        schema_version=run.schema_version,
        is_fixture=run.provider == FAKE_PROVIDER,
        generated_at=run.created_at,
    )
    if run.state != "completed" or run.result_json is None:
        return empty_summary(session_id, "failed", provenance=provenance, error_code=run.error_code)
    r = run.result_json
    return SessionSummary(
        session_id=session_id,
        state="completed",
        recap=r["recap"],
        topics=r["topics"],
        strengths=[SummaryStrength.model_validate(s) for s in r["strengths"]],
        counts=[
            CategoryCount(
                category=c["category"],
                corrections=[FindingRef.model_validate(f) for f in c["corrections"]],
                suggestions=[FindingRef.model_validate(f) for f in c["suggestions"]],
                uncertain=[FindingRef.model_validate(f) for f in c["uncertain"]],
            )
            for c in r["counts"]
        ],
        practice=r["practice"],
        replies=len(r["replies"]),
        unanalyzed_turn_ids=[x["turn_id"] for x in r["replies"] if x["analysis_state"] != "completed"],
        provenance=provenance,
        error_code=None,
    )


async def get_summary(db: AsyncSession, owner: User, session_id: uuid.UUID) -> SessionSummary:
    """Only a summary of the current snapshot is ever returned (never stale, AGENTS.md)."""
    session = await _owned_session(db, owner, session_id)
    if session.status != "ended":
        return empty_summary(session.id, "not_ended")
    snapshot = await load_snapshot(db, session)
    run = await summary_run(db, session.id, snapshot.hash)
    if run is not None and (
        run.state == "completed" or await _job_state(db, session.id, snapshot.hash) == "failed"
    ):
        return _view(session.id, run)
    earlier = await db.scalar(
        select(AnalysisRun.id)
        .where(
            AnalysisRun.scope == "session",
            AnalysisRun.session_id == session.id,
            AnalysisRun.model_role == SUMMARY_ROLE,
            AnalysisRun.state == "completed",
        )
        .limit(1)
    )
    return empty_summary(session.id, "stale" if earlier else "pending")


async def retry_summary(
    db: AsyncSession, owner: User, session_id: uuid.UUID, *, max_attempts: int
) -> SessionSummary:
    """Try again after a failed summary. Does nothing unless the current one failed."""
    session = await _owned_session(db, owner, session_id, for_update=True)
    if session.status == "ended":
        snapshot = await load_snapshot(db, session)
        # A failed job gets a fresh attempt budget; otherwise queue one (a no-op if it exists).
        if not await requeue(db, summary_dedupe_key(session.id, snapshot.hash)):
            await enqueue_summary(db, session, max_attempts=max_attempts, snapshot=snapshot)
    await db.commit()
    return await get_summary(db, owner, session_id)
