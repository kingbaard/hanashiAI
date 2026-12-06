"""M3 voice turns: upload -> ASR -> reply -> TTS -> replay, failures and safe retries.

FR-010–014, FR-112–113, AT-08, AT-12, AT-13, AT-18. Fake (mock) providers throughout.
"""

import dataclasses
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.jobs.handlers import SynthesizeReplyHandler, TranscribeTurnHandler
from app.jobs.queue import ClaimedJob
from app.providers.errors import ProviderErrorCode
from app.providers.fake import (
    FakeAnalysisModel,
    FakeConversationModel,
    FakeSpeechRecognizer,
    FakeSpeechSynthesizer,
)
from app.providers.types import AsrResult, ConversationContext, ConversationReply
from tests.audio_samples import opus, wav
from tests.conftest import drain

pytestmark = pytest.mark.db


def with_providers(ctx: Any, **providers: Any) -> Any:
    return dataclasses.replace(ctx, providers=dataclasses.replace(ctx.providers, **providers))


class RecordingAsr(FakeSpeechRecognizer):
    def __init__(self, text: str = "昨日、友達に映画を見ました。", **kw: Any) -> None:
        super().__init__("recording-asr", **kw)
        self.text = text
        self.received: list[tuple[bytes, str]] = []

    async def transcribe(self, audio: bytes, *, mime_type: str, language: str = "ja") -> AsrResult:
        self._enter()
        self.received.append((audio, mime_type))
        return AsrResult(text=self.text, language=language, provider="fake", model_id=self.model_id)


class RecordingConversation(FakeConversationModel):
    def __init__(self, **kw: Any) -> None:
        super().__init__("recording-conv", **kw)
        self.contexts: list[ConversationContext] = []

    async def generate(self, context: ConversationContext) -> ConversationReply:
        self.contexts.append(context)
        return await super().generate(context)


async def _session(api: httpx.AsyncClient) -> str:
    return str((await api.post("/api/v1/sessions", json={"scenario": "restaurant"})).json()["id"])


async def _upload(
    api: httpx.AsyncClient,
    sid: str,
    audio: bytes | None = None,
    *,
    mime: str = "audio/webm;codecs=opus",
    cid: str | None = None,
    key: str | None = None,
    **headers: str,
) -> httpx.Response:
    return await api.post(
        f"/api/v1/sessions/{sid}/turns/voice",
        data={"client_turn_id": cid or str(uuid.uuid4())},
        files={"audio": ("turn.webm", opus(1.0) if audio is None else audio, mime)},
        headers={"Idempotency-Key": key or f"key-{uuid.uuid4()}", **headers},
    )


def _stored_files(tmp_path: Path) -> list[Path]:
    return [p for p in (tmp_path / "audio").rglob("*") if p.is_file()]


async def test_voice_turn_end_to_end(api: httpx.AsyncClient, job_ctx: Any, tmp_path: Path) -> None:
    asr, conv = RecordingAsr(), RecordingConversation()
    ctx = with_providers(job_ctx, asr=asr, conversation=conv)
    sid = await _session(api)
    recording = opus(1.2)
    r = await _upload(api, sid, recording)
    assert r.status_code == 202, r.text
    turn = r.json()["turn"]
    assert (turn["status"], turn["stage"], turn["input_mode"], turn["text"]) == (
        "queued",
        "transcribing",
        "voice",
        None,
    )
    assert turn["audio"]["status"] == "ready" and abs(turn["audio"]["duration_ms"] - 1200) <= 30
    assert turn["audio"]["mime_type"] == "audio/webm"

    # The original recording is replayable unchanged, same-origin, private.
    original = await api.get(turn["audio"]["url"])
    assert original.status_code == 200 and original.content == recording
    assert original.headers["content-type"] == "audio/webm"
    assert original.headers["cache-control"].startswith("private")
    assert original.headers["x-content-type-options"] == "nosniff"

    assert await drain(ctx) == 2  # transcribe -> streamed reply (text and speech)
    events = (await api.get(f"/api/v1/turns/{turn['id']}/events")).json()
    learner, reply = events["turn"], events["reply"]
    assert events["done"] is True
    assert (learner["status"], learner["text"], learner["revision_no"]) == (
        "completed",
        "昨日、友達に映画を見ました。",
        1,
    )
    assert learner["asr"] == {"provider": "fake", "model_id": "recording-asr", "prompt_version": None}

    # Providers received normalized 16 kHz WAV, not the browser container.
    [(sent, mime)] = asr.received
    assert mime == "audio/wav" and sent.startswith(b"RIFF")
    # Unconfirmed ASR text is labelled as such for the conversation model (TDD §5.3).
    assert conv.contexts[-1].learner_text_source == "asr"

    assert reply["audio"]["status"] == "ready"
    assert reply["audio"]["credit"] == "fake TTS (mock)"
    assert reply["audio"]["model"]["provider"] == "fake"
    spoken = await api.get(reply["audio"]["url"])
    assert spoken.status_code == 200 and spoken.headers["content-type"] == "audio/wav"
    assert spoken.content.startswith(b"RIFF")
    async with ctx.sessionmaker() as db:
        chunks = (await db.execute(text("SELECT seq, audio_status FROM reply_chunks ORDER BY seq"))).all()
    assert chunks and all(status == "ready" for _, status in chunks)
    # learner recording + one audio object per spoken sentence + the joined reply audio
    assert len(_stored_files(tmp_path)) == 2 + len(chunks)

    async with ctx.sessionmaker() as db:
        rev = (await db.execute(text("SELECT actor, confirmed_at FROM transcript_revisions"))).one()
        raw = await db.scalar(text("SELECT raw_asr_text FROM turns WHERE speaker = 'learner'"))
    assert rev.actor == "asr" and rev.confirmed_at is None  # machine hypothesis, not confirmed
    assert raw == "昨日、友達に映画を見ました。"


async def test_identical_retry_stores_one_recording(api: httpx.AsyncClient, tmp_path: Path) -> None:
    sid = await _session(api)
    recording, cid, key = opus(1.0), str(uuid.uuid4()), "voice-retry-key"
    first = await _upload(api, sid, recording, cid=cid, key=key)
    second = await _upload(api, sid, recording, cid=cid, key=key)
    assert (first.status_code, second.status_code) == (202, 200)
    assert first.json()["turn"]["id"] == second.json()["turn"]["id"]
    assert len(_stored_files(tmp_path)) == 1

    different = await _upload(api, sid, opus(1.0, freq=440), cid=cid, key=key)
    assert different.status_code == 409 and different.json()["error"]["code"] == "idempotency_conflict"
    assert len(_stored_files(tmp_path)) == 1


@pytest.mark.parametrize(
    ("audio", "mime", "status", "code"),
    [
        (b"hello", "text/plain", 415, "unsupported_media_type"),
        (b"not really audio" * 100, "audio/webm", 422, "audio_invalid"),
        (opus(0.1), "audio/webm", 422, "audio_too_short"),
        (wav(3.0), "audio/wav", 422, "audio_too_long"),
    ],
)
async def test_rejected_uploads_store_nothing(
    client_factory: Any, migrated_db_url: str, tmp_path: Path, audio: bytes, mime: str, status: int, code: str
) -> None:
    async with client_factory(database_url=migrated_db_url, max_turn_seconds=2) as api:
        api.headers["Origin"] = "http://localhost:8080"
        sid = await _session(api)
        r = await _upload(api, sid, audio, mime=mime)
        assert r.status_code == status, r.text
        assert r.json()["error"]["code"] == code
        assert (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"] == []
    assert _stored_files(tmp_path) == []


async def test_upload_size_limit(client_factory: Any, migrated_db_url: str, tmp_path: Path) -> None:
    async with client_factory(database_url=migrated_db_url, max_audio_bytes=4096) as api:
        api.headers["Origin"] = "http://localhost:8080"
        sid = await _session(api)
        r = await _upload(api, sid, b"\x00" * 200_000)
    assert r.status_code == 413 and r.json()["error"]["code"] == "audio_too_large"
    assert _stored_files(tmp_path) == []


async def test_multipart_without_length_is_rejected_before_parsing() -> None:
    from app.api.limits import BodySizeLimitMiddleware

    sent: list[dict[str, Any]] = []

    async def app(scope: Any, receive: Any, send: Any) -> None:  # pragma: no cover - must not run
        raise AssertionError("body should not reach the app")

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "headers": [(b"content-type", b"multipart/form-data; boundary=x")],
    }
    await BodySizeLimitMiddleware(app, max_bytes=10)(scope, None, send)  # type: ignore[arg-type]
    assert sent[0]["status"] == 411


async def test_voice_requires_key_origin_and_active_session(api: httpx.AsyncClient) -> None:
    sid = await _session(api)
    no_key = await api.post(
        f"/api/v1/sessions/{sid}/turns/voice",
        data={"client_turn_id": str(uuid.uuid4())},
        files={"audio": ("t.webm", opus(1.0), "audio/webm")},
    )
    assert no_key.status_code == 422
    assert (await _upload(api, sid, Origin="https://evil.example")).status_code == 403
    await api.post(f"/api/v1/sessions/{sid}/pause")
    paused = await _upload(api, sid)
    assert paused.status_code == 409 and paused.json()["error"]["code"] == "session_not_active"


async def test_asr_failure_then_retry_reuses_stored_recording(api: httpx.AsyncClient, job_ctx: Any) -> None:
    broken = RecordingAsr(fail_with=ProviderErrorCode.UNAVAILABLE)
    sid = await _session(api)
    tid = (await _upload(api, sid)).json()["turn"]["id"]
    await drain(with_providers(job_ctx, asr=broken))
    assert broken.calls == 3  # bounded retries
    failed = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert failed["done"] and failed["turn"]["status"] == "failed"
    assert failed["turn"]["error"] == {
        "code": "unavailable",
        "message": "Speech recognition is unavailable. Is its server running?",
        "stage": "asr",
    }
    assert failed["turn"]["retryable"] is True

    retry = await api.post(f"/api/v1/turns/{tid}/retry")
    assert retry.status_code == 200 and retry.json()["turn"]["status"] == "queued"
    again = await api.post(f"/api/v1/turns/{tid}/retry")  # no-op while queued
    assert again.status_code == 200
    healthy = RecordingAsr()
    assert await drain(with_providers(job_ctx, asr=healthy)) == 2
    assert healthy.calls == 1
    done = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert done["turn"]["status"] == "completed" and done["reply"]["audio"]["status"] == "ready"
    turns = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert [t["speaker"] for t in turns] == ["learner", "assistant"]


async def test_conversation_failure_retry_does_not_repeat_asr(api: httpx.AsyncClient, job_ctx: Any) -> None:
    asr = RecordingAsr()
    sid = await _session(api)
    tid = (await _upload(api, sid)).json()["turn"]["id"]
    await drain(
        with_providers(
            job_ctx,
            asr=asr,
            conversation=FakeConversationModel("x", fail_with=ProviderErrorCode.CONFIGURATION_ERROR),
        )
    )
    failed = (await api.get(f"/api/v1/turns/{tid}/events")).json()["turn"]
    assert failed["error"]["stage"] == "conversation" and failed["text"] == "昨日、友達に映画を見ました。"
    assert (await api.post(f"/api/v1/turns/{tid}/retry")).status_code == 200
    await drain(with_providers(job_ctx, asr=asr))
    assert asr.calls == 1  # transcript reused
    assert (await api.get(f"/api/v1/turns/{tid}/events")).json()["turn"]["status"] == "completed"


async def test_no_speech_is_not_a_provider_failure(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    tid = (await _upload(api, sid)).json()["turn"]["id"]
    asr = RecordingAsr(text="")
    await drain(with_providers(job_ctx, asr=asr))
    assert asr.calls == 1  # not retried
    turn = (await api.get(f"/api/v1/turns/{tid}/events")).json()["turn"]
    assert turn["error"]["code"] == "no_speech" and turn["retryable"] is False
    retry = await api.post(f"/api/v1/turns/{tid}/retry")
    assert retry.status_code == 409 and retry.json()["error"]["code"] == "not_retryable"
    assert (await _upload(api, sid)).status_code == 202  # the learner can record again


async def test_tts_failure_keeps_reply_text_and_retries_speech_only(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    conv = RecordingConversation()
    sid = await _session(api)
    tid = (await _upload(api, sid)).json()["turn"]["id"]
    await drain(
        with_providers(
            job_ctx, conversation=conv, tts=FakeSpeechSynthesizer("t", fail_with=ProviderErrorCode.TIMEOUT)
        )
    )
    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["done"] and events["turn"]["status"] == "completed"
    reply = events["reply"]
    assert reply["text"] and reply["audio"]["status"] == "failed" and reply["audio"]["url"] is None
    assert reply["audio"]["error"]["stage"] == "tts" and reply["retryable"] is True

    retried = await api.post(f"/api/v1/turns/{reply['id']}/retry")
    assert retried.status_code == 200 and retried.json()["reply"]["audio"]["status"] == "pending"
    assert retried.json()["done"] is False
    await drain(with_providers(job_ctx, conversation=conv))
    final = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert final["reply"]["audio"]["status"] == "ready" and final["reply"]["text"] == reply["text"]
    assert len(conv.contexts) == 1  # the LLM was not called again


async def test_only_latest_turn_of_active_session_can_be_retried(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _session(api)
    first = (await _upload(api, sid)).json()["turn"]["id"]
    await drain(with_providers(job_ctx, asr=RecordingAsr(fail_with=ProviderErrorCode.CONFIGURATION_ERROR)))
    assert (await api.get(f"/api/v1/turns/{first}/events")).json()["turn"]["retryable"] is True

    await api.post(f"/api/v1/sessions/{sid}/pause")
    paused = await api.post(f"/api/v1/turns/{first}/retry")
    assert paused.status_code == 409 and paused.json()["error"]["code"] == "session_not_active"
    await api.post(f"/api/v1/sessions/{sid}/resume")

    await _upload(api, sid)
    await drain(job_ctx)
    stale = await api.post(f"/api/v1/turns/{first}/retry")
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "not_retryable"
    items = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert items[0]["retryable"] is False


async def test_analysis_outage_does_not_block_voice_turn(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """AT-13: the analyzer is down; ASR -> reply -> TTS still completes."""
    ctx = with_providers(job_ctx, analysis=FakeAnalysisModel("down", fail_with=ProviderErrorCode.TIMEOUT))
    sid = await _session(api)
    tid = (await _upload(api, sid)).json()["turn"]["id"]
    assert await drain(ctx, "voice") == 2
    events = (await api.get(f"/api/v1/turns/{tid}/events")).json()
    assert events["done"] and events["reply"]["audio"]["status"] == "ready"
    await drain(ctx, "analysis")
    async with ctx.sessionmaker() as db:
        assert await db.scalar(text("SELECT state FROM jobs WHERE kind = 'analyze_reply'")) == "failed"


async def test_text_turn_replies_are_spoken_too(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": "こんにちは"},
        headers={"Idempotency-Key": "typed-key-123"},
    )
    await drain(job_ctx)
    reply = (await api.get(f"/api/v1/turns/{r.json()['turn']['id']}/events")).json()["reply"]
    assert reply["audio"]["status"] == "ready"
    learner = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"][0]
    assert learner["audio"] is None
    missing = await api.get(f"/api/v1/turns/{learner['id']}/audio")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "audio_not_available"


async def test_audio_is_owner_scoped_and_unknown_turns_404(api: httpx.AsyncClient, job_ctx: Any) -> None:
    assert (await api.get(f"/api/v1/turns/{uuid.uuid4()}/audio")).status_code == 404
    assert (await api.post(f"/api/v1/turns/{uuid.uuid4()}/retry")).status_code == 404
    sid = await _session(api)
    tid = (await _upload(api, sid)).json()["turn"]["id"]
    retry = await api.post(f"/api/v1/turns/{tid}/retry", headers={"Origin": "https://evil.example"})
    assert retry.status_code == 403
    assert (await api.get(f"/api/v1/turns/{tid}/audio")).status_code == 200
    # A session being deleted (M8) is unreadable, including its audio.
    async with job_ctx.sessionmaker() as db:
        await db.execute(text("UPDATE sessions SET status = 'deleting', deletion_requested_at = now()"))
        await db.commit()
    assert (await api.get(f"/api/v1/turns/{tid}/audio")).status_code == 404


async def test_stage_reruns_are_idempotent(api: httpx.AsyncClient, job_ctx: Any, tmp_path: Path) -> None:
    """Crash after a stage committed: re-running it repeats no provider call and leaves no orphan file."""
    asr = RecordingAsr()
    ctx = with_providers(job_ctx, asr=asr)
    sid = await _session(api)
    tid = (await _upload(api, sid)).json()["turn"]["id"]
    await drain(ctx)
    await TranscribeTurnHandler().run(
        ctx, ClaimedJob(uuid.uuid4(), "transcribe_turn", "voice", 2, 3, {"turn_id": tid}, "w")
    )
    assert asr.calls == 1
    reply_id = (await api.get(f"/api/v1/turns/{tid}/events")).json()["reply"]["id"]
    files = _stored_files(tmp_path)
    await SynthesizeReplyHandler().run(
        ctx, ClaimedJob(uuid.uuid4(), "synthesize_reply", "voice", 2, 3, {"turn_id": reply_id}, "w")
    )
    assert _stored_files(tmp_path) == files
    async with ctx.sessionmaker() as db:
        assert await db.scalar(text("SELECT count(*) FROM transcript_revisions")) == 1


async def test_telemetry_covers_every_stage_without_content(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    await _upload(api, sid)
    await drain(with_providers(job_ctx, asr=RecordingAsr(text="秘密のテキストです。")))
    async with job_ctx.sessionmaker() as db:
        stages = set((await db.execute(text("SELECT stage FROM provider_usage_events"))).scalars())
        rows = (
            (await db.execute(text("SELECT row_to_json(e)::text FROM provider_usage_events e")))
            .scalars()
            .all()
        )
        turn_ms = await db.scalar(text("SELECT latency_ms FROM provider_usage_events WHERE stage = 'turn'"))
    assert {"queue", "asr", "conversation", "tts", "turn"} <= stages
    assert turn_ms is not None and turn_ms >= 0
    assert not any("秘密" in r for r in rows)
