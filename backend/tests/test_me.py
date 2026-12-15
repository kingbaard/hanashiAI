"""M1: demo user and profile preferences (FR-002, ADR 002)."""

import httpx
import psycopg
import pytest

pytestmark = pytest.mark.db


async def test_me_is_the_seeded_demo_user(api: httpx.AsyncClient) -> None:
    r = await api.get("/api/v1/me")
    assert r.status_code == 200
    body = r.json()
    assert body["is_demo"] is True
    assert body["preferences"] == {
        "explanation_language": "en",
        "skill_level": "beginner",
        "display": {"furigana": True},
        "partner_thinks": False,
    }
    assert body["partner_thinking_available"] is False  # not configured in tests
    assert (await api.get("/api/v1/me")).json()["id"] == body["id"]  # stable identity


async def test_partial_update_persists(api: httpx.AsyncClient) -> None:
    r = await api.patch("/api/v1/me/preferences", json={"skill_level": "intermediate"})
    assert r.status_code == 200
    assert r.json()["preferences"]["skill_level"] == "intermediate"
    assert r.json()["preferences"]["explanation_language"] == "en"  # untouched

    await api.patch(
        "/api/v1/me/preferences", json={"display": {"furigana": False}, "explanation_language": "ja"}
    )
    prefs = (await api.get("/api/v1/me")).json()["preferences"]  # re-read = survives reload
    assert prefs == {
        "explanation_language": "ja",
        "skill_level": "intermediate",
        "display": {"furigana": False},
        "partner_thinks": False,
    }


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"skill_level": None},
        {"skill_level": "expert"},
        {"explanation_language": "fr"},
        {"display": {"furigana": True, "romaji": True}},
        {"user_id": "someone-else"},
    ],
)
async def test_invalid_updates_rejected(api: httpx.AsyncClient, body: dict[str, object]) -> None:
    r = await api.patch("/api/v1/me/preferences", json=body)
    assert r.status_code == 422
    assert (await api.get("/api/v1/me")).json()["preferences"]["skill_level"] == "beginner"


@pytest.mark.parametrize(
    "origin", [None, "https://evil.example", "http://localhost:8080.evil.example", "null"]
)
async def test_mutation_requires_trusted_origin(api: httpx.AsyncClient, origin: str | None) -> None:
    headers = {"Origin": origin} if origin else {}
    if origin is None:
        del api.headers["Origin"]
    r = await api.patch("/api/v1/me/preferences", json={"skill_level": "advanced"}, headers=headers)
    assert r.status_code == 403
    assert r.json() == {"error": {"code": "origin_not_allowed", "message": "request origin is not allowed"}}
    assert (await api.get("/api/v1/me")).json()["preferences"]["skill_level"] == "beginner"


async def test_reads_do_not_require_origin(api: httpx.AsyncClient) -> None:
    del api.headers["Origin"]
    assert (await api.get("/api/v1/me")).status_code == 200


async def test_trailing_slash_origin_is_normalized(api: httpx.AsyncClient) -> None:
    r = await api.patch(
        "/api/v1/me/preferences",
        json={"skill_level": "advanced"},
        headers={"Origin": "http://localhost:3000"},
    )
    assert r.status_code == 200


async def test_missing_demo_user_is_503(client_factory, migrated_db_url: str) -> None:  # type: ignore[no-untyped-def]
    with psycopg.connect(migrated_db_url.replace("postgresql+psycopg://", "postgresql://", 1)) as conn:
        conn.execute("DELETE FROM users WHERE is_demo")
    async with client_factory(database_url=migrated_db_url) as client:
        r = await client.get("/api/v1/me")
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "not_ready"


async def test_the_partner_may_think_from_the_next_reply(api: httpx.AsyncClient, job_ctx: object) -> None:
    """ADR 038: the choice is stored, and the next reply's request says so."""
    from typing import Any

    from app.providers.fake import FakeConversationModel
    from tests.conftest import drain
    from tests.test_analysis import _say, _session, with_providers

    partner = FakeConversationModel("fake-conversation")
    ctx: Any = with_providers(job_ctx, conversation=partner)
    sid = await _session(api)
    await _say(api, sid, "こんにちは。")
    await drain(ctx, "voice")
    assert partner.inputs[-1].thinking is False
    r = await api.patch("/api/v1/me/preferences", json={"partner_thinks": True})
    assert r.status_code == 200 and r.json()["preferences"]["partner_thinks"] is True
    await _say(api, sid, "元気？")
    await drain(ctx, "voice")
    assert partner.inputs[-1].thinking is True  # same session, next reply
    bad = await api.patch(
        "/api/v1/me/preferences", json={"partner_thinks": True}, headers={"Origin": "https://evil.example"}
    )
    assert bad.status_code == 403
