"""What the learner knows about the partner: friends by name, strangers once introduced (ADR 012)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.domain.personas import persona_for, pool, relationship, says_own_name
from app.prompts.conversation import system_prompt
from app.providers.types import ConversationContext
from tests.conftest import drain
from tests.test_streaming_reply import ScriptedConversation, with_providers

BY_ID = {p.id: p for s in ("free_conversation", "restaurant", "travel", "work_school") for p in pool(s)}


@pytest.mark.parametrize(
    ("who", "text"),
    [
        ("sato", "佐藤です。よろしくお願いします。"),
        ("sato", "私ですか？佐藤と申します。"),
        ("sato", "さとうといいます。"),
        ("kenta", "健太って呼んで！"),
        ("kenta", "俺は健太だよ。"),
        ("mori", "森です。"),
        ("mori", "いらっしゃいませ。私、森と申します。"),
        ("mori", "名前はもりです。"),
        ("okada", "ここの岡田が担当します。"),
    ],
)
def test_giving_their_name(who: str, text: str) -> None:
    assert says_own_name(BY_ID[who], text)


@pytest.mark.parametrize(
    ("who", "text"),
    [
        ("sato", "ご注文はお決まりですか。"),
        ("sato", "佐藤さん、お待たせしました。"),  # someone else
        ("sato", "お砂糖はいかがですか。"),
        ("mori", "週末は森に行きました。"),
        ("mori", "青森です。"),
        ("mori", "大もりですか。"),
    ],
)
def test_not_giving_their_name(who: str, text: str) -> None:
    assert not says_own_name(BY_ID[who], text)


def test_relationships_and_the_partner_is_told() -> None:
    assert relationship("free_conversation", "casual") == "friend"
    assert relationship("free_conversation", "polite") == "stranger"
    assert relationship("work_school", "polite") == "colleague"
    assert relationship("restaurant", "polite") == "stranger"

    def prompt(scenario: str, register: str) -> str:
        return system_prompt(
            ConversationContext(
                scenario=scenario,
                target_register=register,
                skill_level="beginner",
                history=(),
                learner_text="こんにちは。",
                learner_text_source="confirmed",
                persona=BY_ID["kenta"],
            )
        )

    assert "already friends" in prompt("free_conversation", "casual")
    assert "はじめまして、健太です。" in prompt("free_conversation", "polite")
    assert "doesn't know your name" in prompt("restaurant", "polite")


async def _start(api: httpx.AsyncClient, **body: Any) -> str:
    return str((await api.post("/api/v1/sessions", json=body)).json()["id"])


async def _partner(api: httpx.AsyncClient, sid: str) -> dict[str, Any]:
    return dict((await api.get(f"/api/v1/sessions/{sid}/scene")).json()["partner"])


async def _say(api: httpx.AsyncClient, sid: str, n: int) -> str:
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": f"00000000-0000-4000-8000-00000000000{n}", "text": "お名前は？"},
        headers={"Idempotency-Key": f"partner-{n}"},
    )
    assert r.status_code == 202, r.text
    return str(r.json()["turn"]["id"])


@pytest.mark.db
async def test_friends_and_colleagues_are_known_from_the_start(api: httpx.AsyncClient) -> None:
    import uuid

    for body in (
        {"scenario": "free_conversation", "register": "casual"},
        {"scenario": "work_school"},
    ):
        sid = await _start(api, **body)
        persona, partner = persona_for(body["scenario"], uuid.UUID(sid)), await _partner(api, sid)
        assert (partner["name"], partner["reading"]) == (persona.name, persona.reading)
        assert partner["about"] == persona.about and partner["relationship"] != "stranger"


@pytest.mark.db
async def test_a_stranger_is_named_once_they_say_it(api: httpx.AsyncClient, job_ctx: Any) -> None:
    import uuid

    sid = await _start(api, scenario="restaurant")
    persona = persona_for("restaurant", uuid.UUID(sid))
    partner = await _partner(api, sid)
    assert partner["name"] is None and partner["reading"] is None and partner["about"] == persona.about

    await _say(api, sid, 1)
    await drain(with_providers(job_ctx, conversation=ScriptedConversation("いらっしゃいませ。")))
    assert (await _partner(api, sid))["name"] is None
    tid = await _say(api, sid, 2)
    await drain(
        with_providers(
            job_ctx, conversation=ScriptedConversation(f"いらっしゃいませ。{persona.name}と申します。")
        )
    )
    assert (await _partner(api, sid))["name"] == persona.name

    # Cut off before the name: it was not heard.
    reply = (await api.get(f"/api/v1/turns/{tid}/events")).json()["reply"]
    r = await api.post(f"/api/v1/turns/{reply['id']}/interrupt", json={"heard_chunks": 1})
    assert r.status_code == 200
    assert (await _partner(api, sid))["name"] is None
    other = await api.get(f"/api/v1/sessions/{uuid.uuid4()}/scene")
    assert other.status_code == 404
