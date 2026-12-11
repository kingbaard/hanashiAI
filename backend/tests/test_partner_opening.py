"""The partner speaks first (ADR 018)."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from app.prompts.conversation import OPENING_NOTE, build_messages
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.fake import FakeConversationModel
from tests.conftest import drain
from tests.test_transcripts import RecordingConversation, with_providers

pytestmark = pytest.mark.db


async def _open(api: httpx.AsyncClient, **body: Any) -> tuple[str, dict[str, Any]]:
    r = await api.post(
        "/api/v1/sessions", json={"scenario": "free_conversation", "first_speaker": "partner", **body}
    )
    assert r.status_code == 201, r.text
    assert r.json()["turn_count"] == 1
    (turn,) = await _turns(api, r.json()["id"])
    return r.json()["id"], turn


async def _choose_voice(api: httpx.AsyncClient, sid: str) -> None:
    r = await api.post(f"/api/v1/sessions/{sid}/voice", json={"voice": "fake-voice-ja-2"})
    assert r.status_code == 200 and not r.json()["choosing_voice"]


async def _turns(api: httpx.AsyncClient, sid: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    return items


async def _say(api: httpx.AsyncClient, sid: str, text: str = "映画を見ました。") -> httpx.Response:
    return await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": text},
        headers={"Idempotency-Key": f"opening-{uuid.uuid4()}"},
    )


async def test_the_learner_speaks_first_by_default(api: httpx.AsyncClient) -> None:
    r = await api.post("/api/v1/sessions", json={"scenario": "free_conversation"})
    assert r.json()["turn_count"] == 0 and await _turns(api, r.json()["id"]) == []


async def test_the_partner_opens_and_the_learner_answers(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid, turn = await _open(api)
    assert (turn["speaker"], turn["status"], turn["text"]) == ("assistant", "queued", None)
    assert turn["in_reply_to_turn_id"] is None
    assert (await _say(api, sid)).status_code == 409  # not while the partner is about to speak

    model = RecordingConversation()
    ctx = with_providers(job_ctx, conversation=model)
    await _choose_voice(api, sid)
    await drain(ctx)
    (opening,) = await _turns(api, sid)
    assert opening["id"] == turn["id"] and opening["status"] == "completed"
    assert opening["text"] and opening["audio"]["status"] == "ready"
    assert model.contexts[0].opening and build_messages(model.contexts[0])[-1]["content"] == OPENING_NOTE
    events = (await api.get(f"/api/v1/turns/{opening['id']}/events")).json()
    assert events["done"] and events["turn"]["id"] == events["reply"]["id"] == opening["id"]

    assert (await _say(api, sid)).status_code == 202
    await drain(ctx)
    answer = model.contexts[1]
    assert not answer.opening and answer.learner_text == "映画を見ました。"
    assert [(t.speaker, t.text) for t in answer.history] == [("assistant", opening["text"])]
    assert [t["speaker"] for t in await _turns(api, sid)] == ["assistant", "learner", "assistant"]
    assert (await api.get(f"/api/v1/sessions/{sid}/export")).status_code == 200


async def test_the_opening_can_be_interrupted(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid, turn = await _open(api)
    url = f"/api/v1/turns/{turn['id']}/interrupt"
    assert (await api.post(url, json={"heard_chunks": None})).status_code == 409  # nothing said yet
    await drain(job_ctx)
    r = await api.post(url, json={"heard_chunks": None})
    assert r.status_code == 200 and r.json()["reply"]["interruption"] is not None
    assert (await _say(api, sid)).status_code == 202


@pytest.mark.parametrize("begin_instead", [False, True])
async def test_a_failed_opening_can_be_retried_or_ignored(
    api: httpx.AsyncClient, job_ctx: Any, begin_instead: bool
) -> None:
    class Broken(FakeConversationModel):
        async def generate(self, context: Any) -> Any:
            raise ProviderError(ProviderErrorCode.UNAVAILABLE, role="conversation", provider="fake")

    sid, turn = await _open(api)
    await drain(with_providers(job_ctx, conversation=Broken("broken")))
    (failed,) = await _turns(api, sid)
    assert failed["status"] == "failed" and failed["retryable"] and failed["audio"] is None
    retry = f"/api/v1/turns/{turn['id']}/retry"
    if begin_instead:
        assert (await _say(api, sid)).status_code == 202
        assert (await api.post(retry)).status_code == 409
        await drain(job_ctx)
        assert (await _turns(api, sid))[-1]["status"] == "completed"
    else:
        assert (await api.post(retry)).status_code == 200
        await _choose_voice(api, sid)
        await drain(job_ctx)
        (opening,) = await _turns(api, sid)
        assert opening["status"] == "completed" and opening["audio"]["status"] == "ready"
