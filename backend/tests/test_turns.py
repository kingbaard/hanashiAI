"""M2 text turn submission: idempotency, ordering, gating (AT-18, FR-014)."""

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from tests.conftest import drain

pytestmark = pytest.mark.db


async def _session(api: httpx.AsyncClient, scenario: str = "restaurant") -> str:
    r = await api.post("/api/v1/sessions", json={"scenario": scenario})
    return str(r.json()["id"])


async def _submit(
    api: httpx.AsyncClient,
    sid: str,
    text_: str = "メニューをください。",
    *,
    cid: str | None = None,
    key: str | None = None,
) -> httpx.Response:
    return await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": cid or str(uuid.uuid4()), "text": text_},
        headers={"Idempotency-Key": key or f"key-{uuid.uuid4()}"},
    )


async def test_submit_returns_202_with_queued_turn(api: httpx.AsyncClient) -> None:
    sid = await _session(api)
    r = await _submit(api, sid, "  メニューをください。  ")
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["done"] is False and body["reply"] is None and body["poll_after_ms"]
    turn = body["turn"]
    assert (turn["speaker"], turn["status"], turn["sequence_no"], turn["input_mode"]) == (
        "learner",
        "queued",
        1,
        "text",
    )
    assert (turn["text"], turn["revision_no"]) == ("メニューをください。", 1)  # stripped, revision 1


async def test_identical_retry_returns_same_turn_without_duplicates(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid = await _session(api)
    cid, key = str(uuid.uuid4()), "retry-key-0001"
    first = await _submit(api, sid, cid=cid, key=key)
    second = await _submit(api, sid, cid=cid, key=key)
    assert (first.status_code, second.status_code) == (202, 200)
    assert first.json()["turn"]["id"] == second.json()["turn"]["id"]

    await drain(job_ctx)
    third = await _submit(api, sid, cid=cid, key=key)  # retry after the reply exists
    assert third.status_code == 200 and third.json()["reply"] is not None
    turns = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert [t["speaker"] for t in turns] == ["learner", "assistant"]  # one turn, one reply
    async with job_ctx.sessionmaker() as db:
        assert await db.scalar(text("SELECT count(*) FROM jobs WHERE kind = 'conversation_reply'")) == 1


@pytest.mark.parametrize("change", ["text", "key", "client_turn_id"])
async def test_reused_identifier_with_different_payload_is_409(api: httpx.AsyncClient, change: str) -> None:
    sid = await _session(api)
    cid, key = str(uuid.uuid4()), "conflict-key-1"
    assert (await _submit(api, sid, "一つ目", cid=cid, key=key)).status_code == 202
    retry = {
        "text": dict(text_="違う文", cid=cid, key=key),
        "key": dict(text_="一つ目", cid=cid, key="another-key-2"),
        "client_turn_id": dict(text_="一つ目", cid=str(uuid.uuid4()), key=key),
    }[change]
    r = await _submit(api, sid, **retry)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "idempotency_conflict"
    assert len((await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]) == 1


async def test_one_exchange_at_a_time(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    assert (await _submit(api, sid)).status_code == 202
    r = await _submit(api, sid, "もう一つ")
    assert r.status_code == 409 and r.json()["error"]["code"] == "turn_in_progress"
    await drain(job_ctx)
    assert (await _submit(api, sid, "もう一つ")).status_code == 202


@pytest.mark.parametrize("action", ["pause", "end"])
async def test_requires_active_session(api: httpx.AsyncClient, action: str) -> None:
    sid = await _session(api)
    await api.post(f"/api/v1/sessions/{sid}/{action}")
    r = await _submit(api, sid)
    assert r.status_code == 409 and r.json()["error"]["code"] == "session_not_active"


@pytest.mark.parametrize(
    "body",
    [
        {"client_turn_id": str(uuid.uuid4()), "text": "   "},
        {"client_turn_id": str(uuid.uuid4()), "text": "あ" * 501},
        {"client_turn_id": "not-a-uuid", "text": "はい"},
        {"text": "はい"},
        {"client_turn_id": str(uuid.uuid4()), "text": "はい", "speaker": "assistant"},
    ],
)
async def test_validation(api: httpx.AsyncClient, body: dict[str, object]) -> None:
    sid = await _session(api)
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns", json=body, headers={"Idempotency-Key": "valid-key-123"}
    )
    assert r.status_code == 422


@pytest.mark.parametrize("headers", [{}, {"Idempotency-Key": "short"}])
async def test_idempotency_key_required(api: httpx.AsyncClient, headers: dict[str, str]) -> None:
    sid = await _session(api)
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": "はい"},
        headers=headers,
    )
    assert r.status_code == 422


async def test_foreign_origin_and_unknown_session(api: httpx.AsyncClient) -> None:
    sid = await _session(api)
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": "はい"},
        headers={"Idempotency-Key": "valid-key-123", "Origin": "https://evil.example"},
    )
    assert r.status_code == 403
    assert (await _submit(api, str(uuid.uuid4()))).status_code == 404
    assert (await api.get(f"/api/v1/turns/{uuid.uuid4()}/events")).status_code == 404
    assert (await api.get(f"/api/v1/sessions/{uuid.uuid4()}/turns")).status_code == 404


async def test_text_turns_can_be_disabled(client_factory: Any, migrated_db_url: str) -> None:
    async with client_factory(database_url=migrated_db_url, enable_text_turns=False) as api:
        api.headers["Origin"] = "http://localhost:8080"
        sid = await _session(api)
        r = await _submit(api, sid)
    assert r.status_code == 403 and r.json()["error"]["code"] == "text_turns_disabled"
