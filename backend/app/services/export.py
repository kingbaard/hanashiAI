"""JSON export of a session (M8; PRD FR-102, AT-15). Owner-scoped like every read."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AnalysisRun, FeedbackItem, SceneStateRow, TranscriptRevision, User
from app.db.models import Turn as TurnRow
from app.domain.catalog import SCENARIOS_BY_ID
from app.domain.scenes import SceneState
from app.providers.fake import PROVIDER as FAKE_PROVIDER
from app.providers.protocols import DictionaryProvider
from app.schemas.analysis import Assessments
from app.schemas.export import (
    ExportAnalysisRun,
    ExportAssistantTurn,
    ExportLearnerTurn,
    ExportRecording,
    ExportRevision,
    ExportSceneVersion,
    ExportSpeech,
    ExportSummary,
    ExportTurn,
    SessionExport,
)
from app.services import scenes
from app.services.analysis import _item
from app.services.session_summary import SUMMARY_ROLE, load_snapshot
from app.services.sessions import get_session
from app.services.transcripts import ANALYSIS_ROLE
from app.services.turns import _owned_session, heard_text

NOTES = [
    "Learner turns keep the speech recognizer's text (raw_asr_text) unchanged; each revision "
    "records whether it came from the recognizer or from an edit.",
    "Analyses are AI output checked by server-side rules, not by a teacher. 'findings' passed "
    "those checks; 'withheld' did not and are not mistakes. Only runs marked current are shown "
    "in the app; the others belong to earlier revisions or failed.",
    "is_fixture marks output of the built-in test analyzer, not a language model.",
    "Audio recordings are not included in this file.",
]


def _run(run: AnalysisRun, items: list[FeedbackItem], current: bool) -> ExportAnalysisRun:
    out = [_item(i) for i in items]
    return ExportAnalysisRun(
        id=run.id,
        state=run.state,
        current=current,
        provider=run.provider,
        model_id=run.model_id,
        prompt_version=run.prompt_version,
        schema_version=run.schema_version,
        dictionary_version=run.dictionary_version,
        is_fixture=run.provider == FAKE_PROVIDER,
        created_at=run.created_at,
        error_code=run.error_code,
        assessments=Assessments.from_stored(run.result_json) if run.result_json else None,
        findings=[i for i in out if i.verification_state == "accepted"],
        withheld=[i for i in out if i.verification_state != "accepted"],
    )


async def export_session(
    db: AsyncSession, owner: User, session_id: uuid.UUID, dictionary: DictionaryProvider
) -> SessionExport:
    session = await _owned_session(db, owner, session_id)
    turns = (
        await db.scalars(
            select(TurnRow).where(TurnRow.session_id == session.id).order_by(TurnRow.sequence_no)
        )
    ).all()
    revisions: dict[uuid.UUID, list[TranscriptRevision]] = defaultdict(list)
    for r in (
        await db.scalars(
            select(TranscriptRevision)
            .join(TurnRow, TurnRow.id == TranscriptRevision.turn_id)
            .where(TurnRow.session_id == session.id)
            .order_by(TranscriptRevision.revision_no)
        )
    ).all():
        revisions[r.turn_id].append(r)
    runs = (
        await db.scalars(
            select(AnalysisRun).where(AnalysisRun.session_id == session.id).order_by(AnalysisRun.created_at)
        )
    ).all()
    items: dict[uuid.UUID, list[FeedbackItem]] = defaultdict(list)
    for i in (
        await db.scalars(
            select(FeedbackItem)
            .where(FeedbackItem.analysis_run_id.in_([r.id for r in runs]))
            .order_by(FeedbackItem.position)
        )
    ).all():
        items[i.analysis_run_id].append(i)

    turn_runs: dict[tuple[uuid.UUID, int], list[AnalysisRun]] = defaultdict(list)
    for run in runs:
        if run.scope == "turn" and run.model_role == ANALYSIS_ROLE and run.turn_id and run.revision_no:
            turn_runs[(run.turn_id, run.revision_no)].append(run)

    out: list[ExportTurn] = []
    for t in turns:
        learner = assistant = None
        if t.speaker == "learner":
            learner = ExportLearnerTurn(
                input_mode=t.input_mode,
                raw_asr_text=t.raw_asr_text,
                asr_provider=t.asr_provider,
                asr_model_id=t.asr_model_id,
                recording=ExportRecording(mime_type=t.audio_mime, duration_ms=t.audio_duration_ms)
                if t.audio_key
                else None,
                current_revision_no=t.current_revision_no,
                revisions=[
                    ExportRevision(
                        revision_no=r.revision_no,
                        text=r.text,
                        actor=r.actor,
                        created_at=r.created_at,
                        confirmed_at=r.confirmed_at,
                        current=r.revision_no == t.current_revision_no,
                        analyses=[
                            _run(
                                run,
                                items[run.id],
                                current=r.revision_no == t.current_revision_no
                                and run.state in ("completed", "failed"),
                            )
                            for run in turn_runs[(t.id, r.revision_no)]
                        ],
                    )
                    for r in revisions[t.id]
                ],
            )
        else:
            assistant = ExportAssistantTurn(
                in_reply_to_turn_id=t.in_reply_to_turn_id,
                text=t.ai_text,
                heard_text=await heard_text(db, t) if t.ai_interrupted_at else None,
                interrupted_at=t.ai_interrupted_at,
                provider=t.ai_provider,
                model_id=t.ai_model_id,
                prompt_version=t.ai_prompt_version,
                speech=ExportSpeech(
                    provider=t.tts_provider,
                    model_id=t.tts_model_id,
                    voice=t.tts_voice,
                    voice_label=t.tts_voice_label,
                    credit=t.tts_credit,
                )
                if t.tts_provider
                else None,
            )
        out.append(
            ExportTurn(
                id=t.id,
                sequence_no=t.sequence_no,
                speaker=t.speaker,
                status=t.status,
                created_at=t.created_at,
                learner=learner,
                assistant=assistant,
            )
        )

    current_hash = (await load_snapshot(db, session)).hash if session.status == "ended" else None
    summaries = [
        ExportSummary(
            id=run.id,
            state=run.state,
            current=run.state == "completed" and run.source_snapshot_hash == current_hash,
            source_snapshot_hash=run.source_snapshot_hash or "",
            provider=run.provider,
            model_id=run.model_id,
            prompt_version=run.prompt_version,
            schema_version=run.schema_version,
            is_fixture=run.provider == FAKE_PROVIDER,
            created_at=run.created_at,
            error_code=run.error_code,
            content=run.result_json,
        )
        for run in runs
        if run.scope == "session" and run.model_role == SUMMARY_ROLE
    ]
    scene_rows = (
        await db.scalars(
            select(SceneStateRow)
            .where(SceneStateRow.session_id == session.id)
            .order_by(SceneStateRow.version)
        )
    ).all()
    scene_versions = [
        ExportSceneVersion(
            version=row.version,
            source_turn_id=row.source_turn_id,
            state=row.state,
            calls=row.calls,
            provider=row.provider,
            model_id=row.model_id,
            prompt_version=row.prompt_version,
            is_fixture=row.provider == FAKE_PROVIDER,
            created_at=row.created_at,
        )
        for row in scene_rows
    ]
    scenario = SCENARIOS_BY_ID.get(session.scenario)
    return SessionExport(
        exported_at=datetime.now(UTC),
        session=await get_session(db, owner, session.id),
        scenario_title=scenario.title if scenario else None,
        turns=out,
        summaries=summaries,
        scene_versions=scene_versions,
        objectives=await scenes.objectives_out(
            db, session.id, SceneState.model_validate(scene_rows[-1].state) if scene_rows else None
        ),
        dictionary=dictionary.get_version(),
        notes=NOTES,
    )
