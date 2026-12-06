"""M4 exit tests: transcript revisions, edit/confirm/revert, conflicts, stale analysis protection."""

import asyncio
import dataclasses
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select, text

from app.db.models import AnalysisRun, FeedbackItem
from app.db.models import Turn as TurnRow
from app.providers.errors import ProviderErrorCode
from app.providers.fake import FakeAnalysisModel, FakeConversationModel, FakeSpeechRecognizer
from app.providers.types import (
    AsrResult,
    ConversationContext,
    ConversationReply,
    ReplyAnalysisInput,
    ReplyAnalysisOutput,
)
from app.services.transcripts import current_analysis
from tests.audio_samples import opus
from tests.conftest import drain

pytestmark = pytest.mark.db

ASR_TEXT = "昨日、友達に映画を見ました。"  # ASR heard に; the learner said と (PRD AT-01)
SAID = "昨日、友達と映画を見ました。"


def with_providers(ctx: Any, **providers: Any) -> Any:
    return dataclasses.replace(ctx, providers=dataclasses.replace(ctx.providers, **providers))


class FixedAsr(FakeSpeechRecognizer):
    def __init__(self, text_: str = ASR_TEXT) -> None:
        super().__init__("fixed-asr")
        self.text = text_

    async def transcribe(self, audio: bytes, *, mime_type: str, language: str = "ja") -> AsrResult:
        self._enter()
        return AsrResult(text=self.text, language=language, provider="fake", model_id=self.model_id)


class RecordingConversation(FakeConversationModel):
    def __init__(self) -> None:
        super().__init__("recording-conv")
        self.contexts: list[ConversationContext] = []

    async def generate(self, context: ConversationContext) -> ConversationReply:
        self.contexts.append(context)
        return await super().generate(context)


async def _session(api: httpx.AsyncClient) -> str:
    return str((await api.post("/api/v1/sessions", json={"scenario": "free_conversation"})).json()["id"])


async def _voice_turn(api: httpx.AsyncClient, ctx: Any, sid: str) -> str:
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns/voice",
        data={"client_turn_id": str(uuid.uuid4())},
        files={"audio": ("turn.webm", opus(1.0), "audio/webm;codecs=opus")},
        headers={"Idempotency-Key": f"key-{uuid.uuid4()}"},
    )
    assert r.status_code == 202, r.text
    await drain(ctx, "voice")
    return str(r.json()["turn"]["id"])


async def _patch(api: httpx.AsyncClient, tid: str, **body: Any) -> httpx.Response:
    return await api.patch(f"/api/v1/turns/{tid}/transcript", json=body)


async def _current_findings(ctx: Any, tid: str) -> tuple[int | None, list[str]]:
    """(revision of the current analysis, suggestions in it), as a display would read them."""
    async with ctx.sessionmaker() as db:
        turn = await db.get(TurnRow, uuid.UUID(tid))
        assert turn is not None
        run = await current_analysis(db, turn)
        if run is None or run.result_json is None:
            return (run.revision_no if run else None), []
        items = (
            await db.scalars(
                select(FeedbackItem)
                .where(FeedbackItem.analysis_run_id == run.id)
                .order_by(FeedbackItem.position)
            )
        ).all()
    return run.revision_no, [i.suggestion or i.original_text for i in items]


async def test_asr_correction_withdraws_the_particle_error(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """M4 exit test / AT-01 / FR-020–023: raw ASR is kept, the old finding stops being current."""
    ctx = with_providers(job_ctx, asr=FixedAsr())
    sid = await _session(api)
    tid = await _voice_turn(api, ctx, sid)
    await drain(ctx, "analysis")
    assert await _current_findings(ctx, tid) == (1, ["と"])  # fixture: particle error on に

    turn, reply = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert (turn["text"], turn["original_text"], turn["confirmed"]) == (ASR_TEXT, ASR_TEXT, False)
    recording = (await api.get(turn["audio"]["url"])).content

    r = await _patch(api, tid, action="edit", expected_revision_no=1, text=SAID)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["original_text"] == ASR_TEXT and body["current_revision_no"] == 2 and body["confirmed"]
    assert [(v["revision_no"], v["text"], v["actor"]) for v in body["revisions"]] == [
        (1, ASR_TEXT, "asr"),
        (2, SAID, "learner"),
    ]
    # Until the new revision is analyzed nothing is current: the old finding is not shown.
    assert await _current_findings(ctx, tid) == (None, [])
    await drain(ctx, "analysis")
    assert await _current_findings(ctx, tid) == (2, [])  # no fixture for と: no finding

    after = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert (after[0]["text"], after[0]["original_text"], after[0]["revision_no"]) == (SAID, ASR_TEXT, 2)
    assert (await api.get(turn["audio"]["url"])).content == recording  # audio unchanged
    assert after[1]["text"] == reply["text"]  # the AI reply is not rewritten
    async with ctx.sessionmaker() as db:
        runs = (
            await db.execute(text("SELECT revision_no, state FROM analysis_runs ORDER BY revision_no"))
        ).all()
        generation = await db.scalar(text("SELECT analysis_generation FROM sessions"))
    assert [tuple(r) for r in runs] == [(1, "completed"), (2, "completed")]  # provenance kept
    assert generation == 1


async def test_later_replies_use_the_corrected_text(api: httpx.AsyncClient, job_ctx: Any) -> None:
    conv = RecordingConversation()
    ctx = with_providers(job_ctx, asr=FixedAsr(), conversation=conv)
    sid = await _session(api)
    tid = await _voice_turn(api, ctx, sid)
    assert conv.contexts[0].learner_text_source == "asr"
    assert (await _patch(api, tid, action="edit", expected_revision_no=1, text=SAID)).status_code == 200
    await _voice_turn(api, ctx, sid)
    assert conv.contexts[1].history[0].text == SAID


async def test_concurrent_edits_one_wins_the_other_conflicts(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """M4 exit test: two edits of the same revision -> one 200, one 409; no lost edit."""
    ctx = with_providers(job_ctx, asr=FixedAsr())
    tid = await _voice_turn(api, ctx, await _session(api))
    a, b = await asyncio.gather(
        _patch(api, tid, action="edit", expected_revision_no=1, text="編集A。"),
        _patch(api, tid, action="edit", expected_revision_no=1, text="編集B。"),
    )
    assert sorted([a.status_code, b.status_code]) == [200, 409]
    winner, loser = (a, b) if a.status_code == 200 else (b, a)
    assert loser.json()["error"]["code"] == "revision_conflict"
    current = (await api.get(f"/api/v1/turns/{tid}/transcript")).json()
    assert current["current_revision_no"] == 2
    assert current["revisions"][-1]["text"] == winner.json()["revisions"][-1]["text"]
    # The loser reloads and applies its edit on top: nothing is lost.
    retry = await _patch(api, tid, action="edit", expected_revision_no=2, text="編集C。")
    assert retry.status_code == 200 and retry.json()["current_revision_no"] == 3


async def test_late_analysis_of_an_old_revision_never_becomes_current(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    """M4 exit test: revision 1's analysis finishing after revision 2 exists is superseded."""

    class EditsDuringAnalysis(FakeAnalysisModel):
        async def analyze_reply(self, context: ReplyAnalysisInput) -> ReplyAnalysisOutput:
            output = await super().analyze_reply(context)
            if context.revision_no == 1:  # the learner edits while revision 1 is being analyzed
                r = await _patch(api, context.turn_id, action="edit", expected_revision_no=1, text=SAID)
                assert r.status_code == 200
            return output

    ctx = with_providers(job_ctx, asr=FixedAsr(), analysis=EditsDuringAnalysis("slow-analysis"))
    tid = await _voice_turn(api, ctx, await _session(api))
    await drain(ctx, "analysis")
    async with ctx.sessionmaker() as db:
        runs = (await db.scalars(select(AnalysisRun).order_by(AnalysisRun.revision_no))).all()
    assert [(r.revision_no, r.state) for r in runs] == [(1, "superseded"), (2, "completed")]
    assert runs[0].result_json is None  # the stale result is never stored as a result
    assert await _current_findings(ctx, tid) == (2, [])


async def test_analysis_of_a_replaced_revision_is_skipped(api: httpx.AsyncClient, job_ctx: Any) -> None:
    analysis = FakeAnalysisModel("counting")
    ctx = with_providers(job_ctx, asr=FixedAsr(), analysis=analysis)
    tid = await _voice_turn(api, ctx, await _session(api))
    await _patch(api, tid, action="edit", expected_revision_no=1, text=SAID)
    await drain(ctx, "analysis")
    assert analysis.calls == 1  # only revision 2 was sent to the analyzer
    async with ctx.sessionmaker() as db:
        states = (await db.execute(text("SELECT revision_no, state FROM analysis_runs ORDER BY 1"))).all()
    assert [tuple(s) for s in states] == [(1, "superseded"), (2, "completed")]


async def test_rerun_of_an_analysis_job_stores_one_run(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """A job re-run after a crash (lease expiry) must not store a second result."""
    ctx = with_providers(job_ctx, asr=FixedAsr())
    await _voice_turn(api, ctx, await _session(api))
    await drain(ctx, "analysis")
    async with ctx.sessionmaker() as db:
        await db.execute(
            text("UPDATE jobs SET state = 'queued', finished_at = NULL WHERE kind = 'analyze_reply'")
        )
        await db.commit()
    await drain(ctx, "analysis")
    async with ctx.sessionmaker() as db:
        assert await db.scalar(text("SELECT count(*) FROM analysis_runs")) == 1


async def test_permanent_analysis_failure_is_recorded_for_the_current_revision(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    ctx = with_providers(
        job_ctx, asr=FixedAsr(), analysis=FakeAnalysisModel("down", fail_with=ProviderErrorCode.TIMEOUT)
    )
    tid = await _voice_turn(api, ctx, await _session(api))
    await drain(ctx, "analysis")
    async with ctx.sessionmaker() as db:
        turn = await db.get(TurnRow, uuid.UUID(tid))
        assert turn is not None
        run = await current_analysis(db, turn)
    assert run is not None and (run.state, run.error_code, run.result_json) == ("failed", "timeout", None)


async def test_confirm_and_unchanged_edit_add_no_revision(api: httpx.AsyncClient, job_ctx: Any) -> None:
    ctx = with_providers(job_ctx, asr=FixedAsr())
    tid = await _voice_turn(api, ctx, await _session(api))
    r = await _patch(api, tid, action="confirm", expected_revision_no=1)
    assert r.status_code == 200
    assert (r.json()["current_revision_no"], r.json()["confirmed"], len(r.json()["revisions"])) == (
        1,
        True,
        1,
    )
    r = await _patch(api, tid, action="edit", expected_revision_no=1, text=f"  {ASR_TEXT} ")
    assert r.status_code == 200 and len(r.json()["revisions"]) == 1
    async with ctx.sessionmaker() as db:
        jobs = await db.scalar(text("SELECT count(*) FROM jobs WHERE kind = 'analyze_reply'"))
    assert jobs == 1  # no re-analysis for unchanged text
    turns = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert turns["turn"]["confirmed"] is True


async def test_revert_adds_a_revision_with_the_earlier_text(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """FR-022: reverting restores a prior transcript as a new revision, audio unchanged."""
    ctx = with_providers(job_ctx, asr=FixedAsr())
    tid = await _voice_turn(api, ctx, await _session(api))
    await _patch(api, tid, action="edit", expected_revision_no=1, text=SAID)
    r = await _patch(api, tid, action="revert", expected_revision_no=2, revert_to_revision_no=1)
    assert r.status_code == 200
    body = r.json()
    assert body["current_revision_no"] == 3
    assert [(v["revision_no"], v["text"]) for v in body["revisions"]] == [
        (1, ASR_TEXT),
        (2, SAID),
        (3, ASR_TEXT),
    ]
    await drain(ctx, "analysis")
    assert await _current_findings(ctx, tid) == (3, ["と"])  # analysed again as revision 3

    missing = await _patch(api, tid, action="revert", expected_revision_no=3, revert_to_revision_no=9)
    assert missing.status_code == 422 and missing.json()["error"]["code"] == "unknown_revision"


async def test_typed_turn_transcript_is_confirmed_learner_text(api: httpx.AsyncClient) -> None:
    sid = await _session(api)
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": "こんにちは。"},
        headers={"Idempotency-Key": f"key-{uuid.uuid4()}"},
    )
    tid = r.json()["turn"]["id"]
    assert (r.json()["turn"]["original_text"], r.json()["turn"]["confirmed"]) == (None, True)
    body = (await api.get(f"/api/v1/turns/{tid}/transcript")).json()
    assert (body["original_text"], body["confirmed"], body["revisions"][0]["actor"]) == (
        None,
        True,
        "learner",
    )


@pytest.mark.parametrize(
    "body",
    [
        {"action": "edit", "expected_revision_no": 1},  # no text
        {"action": "edit", "expected_revision_no": 1, "text": "   "},
        {"action": "confirm", "expected_revision_no": 1, "text": "x"},
        {"action": "revert", "expected_revision_no": 1},
        {"action": "edit", "expected_revision_no": 0, "text": "x"},
        {"action": "edit", "expected_revision_no": 1, "text": "あ" * 501},
        {"action": "rewrite", "expected_revision_no": 1, "text": "x"},
    ],
)
async def test_invalid_requests_are_422(api: httpx.AsyncClient, body: dict[str, Any]) -> None:
    assert (await _patch(api, str(uuid.uuid4()), **body)).status_code == 422


async def test_errors_origin_ownership_and_non_editable_turns(api: httpx.AsyncClient, job_ctx: Any) -> None:
    ctx = with_providers(job_ctx, asr=FixedAsr())
    sid = await _session(api)
    tid = await _voice_turn(api, ctx, sid)
    edit = {"action": "edit", "expected_revision_no": 1, "text": SAID}

    bad_origin = await api.patch(
        f"/api/v1/turns/{tid}/transcript", json=edit, headers={"Origin": "https://evil.example"}
    )
    assert bad_origin.status_code == 403
    assert (await _patch(api, str(uuid.uuid4()), **edit)).status_code == 404
    stale = await _patch(api, tid, action="confirm", expected_revision_no=7)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "revision_conflict"

    reply_id = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"][1]["id"]
    for r in (await _patch(api, reply_id, **edit), await api.get(f"/api/v1/turns/{reply_id}/transcript")):
        assert r.status_code == 409 and r.json()["error"]["code"] == "transcript_not_editable"

    # A voice turn that has not been transcribed yet has nothing to edit.
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns/voice",
        data={"client_turn_id": str(uuid.uuid4())},
        files={"audio": ("turn.webm", opus(1.0), "audio/webm;codecs=opus")},
        headers={"Idempotency-Key": f"key-{uuid.uuid4()}"},
    )
    pending = r.json()["turn"]["id"]
    assert r.json()["turn"]["confirmed"] is None
    assert (await _patch(api, pending, **edit)).json()["error"]["code"] == "transcript_not_editable"
    assert (await _patch(api, tid, **edit)).status_code == 200  # nothing above changed the turn


async def test_ended_session_transcripts_can_still_be_corrected(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """Review after the conversation: editing never needs a new reply."""
    ctx = with_providers(job_ctx, asr=FixedAsr())
    sid = await _session(api)
    tid = await _voice_turn(api, ctx, sid)
    assert (await api.post(f"/api/v1/sessions/{sid}/end")).status_code == 200
    assert (await _patch(api, tid, action="edit", expected_revision_no=1, text=SAID)).status_code == 200
