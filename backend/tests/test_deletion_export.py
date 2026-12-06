"""M8: session deletion with tracked audio purge (FR-100) and JSON export (FR-102, AT-15)."""

from __future__ import annotations

import dataclasses
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import func, select, text

from app.audio.store import FilesystemAudioStore
from app.db.models import (
    AnalysisRun,
    ConversationSession,
    FeedbackItem,
    Job,
    ProviderUsageEvent,
    ReplyChunk,
    TranscriptRevision,
    Turn,
)
from tests.conftest import drain
from tests.test_analysis import _say, _session
from tests.test_session_summary import ERROR, FIXED, _edit
from tests.test_voice_turns import RecordingAsr, _stored_files, _upload, with_providers

pytestmark = pytest.mark.db


async def _voice_session(api: httpx.AsyncClient, ctx: Any) -> tuple[str, str]:
    sid = await _session(api)
    r = await _upload(api, sid)
    assert r.status_code == 202, r.text
    await drain(ctx, "voice")
    return sid, str(r.json()["turn"]["id"])


async def _count(ctx: Any, model: Any, *where: Any) -> int:
    async with ctx.sessionmaker() as db:
        return int(await db.scalar(select(func.count()).select_from(model).where(*where)) or 0)


async def test_delete_hides_the_session_and_purges_all_audio(
    api: httpx.AsyncClient, job_ctx: Any, tmp_path: Path
) -> None:
    sid, tid = await _voice_session(api, job_ctx)
    await drain(job_ctx, "analysis")
    async with job_ctx.sessionmaker() as db:
        chunk_keys = (
            await db.scalars(select(ReplyChunk.audio_key).where(ReplyChunk.audio_key.is_not(None)))
        ).all()
    # The learner's recording, each streamed sentence and the whole reply (ADR 005).
    assert chunk_keys and len(_stored_files(tmp_path)) >= 2 + len(chunk_keys)

    r = await api.delete(f"/api/v1/sessions/{sid}")
    assert r.status_code == 204 and r.content == b""
    # Gone from every read at once, before the purge runs.
    for path in ("", "/turns", "/summary", "/export", "/analyses"):
        assert (await api.get(f"/api/v1/sessions/{sid}{path}")).status_code == 404, path
    assert (await api.get(f"/api/v1/turns/{tid}/audio")).status_code == 404
    assert (await api.get("/api/v1/sessions")).json()["items"] == []
    assert (await api.delete(f"/api/v1/sessions/{sid}")).status_code == 404

    await drain(job_ctx, "analysis")
    assert _stored_files(tmp_path) == []
    session_id = uuid.UUID(sid)
    assert await _count(job_ctx, ConversationSession, ConversationSession.id == session_id) == 0
    assert await _count(job_ctx, Turn, Turn.session_id == session_id) == 0
    for model in (TranscriptRevision, ReplyChunk, FeedbackItem):
        assert await _count(job_ctx, model) == 0, model
    assert await _count(job_ctx, AnalysisRun, AnalysisRun.session_id == session_id) == 0
    assert await _count(job_ctx, ProviderUsageEvent, ProviderUsageEvent.session_id == session_id) == 0


async def test_delete_requires_an_allowed_origin(api: httpx.AsyncClient) -> None:
    sid = await _session(api)
    r = await api.delete(f"/api/v1/sessions/{sid}", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    assert (await api.get(f"/api/v1/sessions/{sid}")).status_code == 200


async def test_storage_failure_is_retried_until_the_audio_is_gone(
    api: httpx.AsyncClient, job_ctx: Any, tmp_path: Path
) -> None:
    sid, _ = await _voice_session(api, job_ctx)
    await drain(job_ctx, "analysis")
    store: FilesystemAudioStore = job_ctx.audio_store
    failures = [OSError("disk busy")]

    class FlakyStore:
        async def put(self, *a: Any) -> str:
            raise AssertionError("not used")

        async def read(self, key: str) -> tuple[bytes, str]:
            return await store.read(key)

        async def delete(self, key: str) -> None:
            if failures:
                raise failures.pop()
            await store.delete(key)

    flaky = dataclasses.replace(job_ctx, audio_store=FlakyStore())
    assert (await api.delete(f"/api/v1/sessions/{sid}")).status_code == 204
    await drain(flaky, "analysis", max_jobs=1)  # first attempt: content detached, storage fails
    async with job_ctx.sessionmaker() as db:
        tombstone = await db.get(ConversationSession, uuid.UUID(sid))
        assert tombstone is not None and tombstone.status == "deleting"
        assert len(tombstone.purge_audio_keys) == len(_stored_files(tmp_path)) >= 2
        assert await db.scalar(select(func.count()).select_from(Turn)) == 0
    await drain(flaky, "analysis")
    assert _stored_files(tmp_path) == []
    assert await _count(job_ctx, ConversationSession, ConversationSession.id == uuid.UUID(sid)) == 0


async def test_queued_work_is_cancelled_and_running_work_awaited(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _session(api)
    tid = await _say(api, sid, ERROR)  # reply (voice lane) and analysis (analysis lane) queued
    async with job_ctx.sessionmaker() as db:
        await db.execute(
            text(
                "UPDATE jobs SET state = 'running', lease_owner = 'other', "
                "lease_until = now() + interval '1 hour' WHERE kind = 'conversation_reply'"
            )
        )
        await db.commit()
    assert (await api.delete(f"/api/v1/sessions/{sid}")).status_code == 204

    await drain(job_ctx, "analysis", max_jobs=1)  # the purge waits for the running reply
    async with job_ctx.sessionmaker() as db:
        analysis = await db.scalar(select(Job).where(Job.kind == "analyze_reply"))
        purge = await db.scalar(select(Job).where(Job.kind == "purge_session"))
        assert analysis is not None and (analysis.state, analysis.last_error) == ("failed", "session_deleted")
        assert purge is not None and purge.state == "queued" and purge.last_error
        assert await db.get(Turn, uuid.UUID(tid)) is not None
        await db.execute(text("UPDATE jobs SET state = 'succeeded' WHERE kind = 'conversation_reply'"))
        await db.execute(text("UPDATE jobs SET run_after = now() WHERE kind = 'purge_session'"))
        await db.commit()
    await drain(job_ctx, "analysis")
    assert await _count(job_ctx, Turn, Turn.session_id == uuid.UUID(sid)) == 0


async def test_jobs_of_a_deleted_session_call_no_provider(api: httpx.AsyncClient, job_ctx: Any) -> None:
    asr = RecordingAsr()
    ctx = with_providers(job_ctx, asr=asr)
    sid = await _session(api)
    assert (await _upload(api, sid)).status_code == 202
    assert (await api.delete(f"/api/v1/sessions/{sid}")).status_code == 204
    await drain(ctx, "voice")
    assert asr.calls == 0


async def test_export_separates_asr_revisions_replies_and_ai_feedback(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    """M8 exit test / AT-15: provenance and annotations of each revision are preserved."""
    sid, voice_tid = await _voice_session(api, job_ctx)
    tid = await _say(api, sid, ERROR)
    await drain(job_ctx, "voice")
    await drain(job_ctx, "analysis")
    await _edit(api, tid, FIXED)
    assert (await api.post(f"/api/v1/sessions/{sid}/end")).status_code == 200
    await drain(job_ctx, "analysis")

    r = await api.get(f"/api/v1/sessions/{sid}/export")
    assert r.status_code == 200
    assert r.headers["content-disposition"].startswith('attachment; filename="hanashi-session-')
    data = r.json()
    assert (data["format"], data["format_version"], data["session"]["id"]) == (
        "hanashi.session-export",
        1,
        sid,
    )
    assert data["dictionary"]["is_fixture"] is True
    turns = {t["id"]: t for t in data["turns"]}

    voice = turns[voice_tid]["learner"]
    assert voice["input_mode"] == "voice" and voice["asr_provider"] == "fake"
    assert voice["recording"]["included"] is False and voice["recording"]["mime_type"]
    assert voice["revisions"][0]["actor"] == "asr" and voice["revisions"][0]["text"] == voice["raw_asr_text"]

    typed = turns[tid]["learner"]
    assert typed["current_revision_no"] == 2
    old, new = typed["revisions"]
    # A typed reply starts as the learner's own revision; a spoken one as the recognizer's (above).
    assert (old["text"], old["actor"], old["current"]) == (ERROR, "learner", False)
    assert (new["text"], new["actor"], new["current"]) == (FIXED, "learner", True)
    [old_run] = old["analyses"]
    assert old_run["current"] is False and old_run["is_fixture"] is True
    [finding] = old_run["findings"]
    assert (finding["original_text"], finding["suggestion"], finding["start_cp"], finding["end_cp"]) == (
        "に",
        "と",
        5,
        6,
    )
    [new_run] = new["analyses"]
    assert new_run["current"] is True and new_run["findings"] == []
    assert new_run["model_id"] and new_run["prompt_version"] and new_run["schema_version"]

    reply = next(t for t in data["turns"] if t["assistant"] and t["assistant"]["in_reply_to_turn_id"] == tid)
    assert reply["assistant"]["provider"] == "fake" and reply["assistant"]["text"]
    assert reply["learner"] is None and turns[tid]["assistant"] is None

    [summary] = [s for s in data["summaries"] if s["state"] == "completed" and s["current"]]
    assert summary["content"]["recap"] and summary["is_fixture"] is True
    assert len(data["notes"]) >= 3
