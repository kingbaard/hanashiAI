"""M1: scenarios and session lifecycle (FR-003, FR-004)."""

import uuid

import httpx
import psycopg
import pytest

pytestmark = pytest.mark.db


async def _create(api: httpx.AsyncClient, **body: object) -> dict[str, object]:
    r = await api.post("/api/v1/sessions", json=body or {"scenario": "restaurant"})
    assert r.status_code == 201, r.text
    data: dict[str, object] = r.json()
    return data


async def test_scenario_catalog_matches_prd(api: httpx.AsyncClient) -> None:
    items = (await api.get("/api/v1/scenarios")).json()["items"]
    by_id = {s["id"]: s for s in items}
    assert set(by_id) == {"free_conversation", "restaurant", "travel", "work_school", "storytelling"}
    assert by_id["storytelling"]["registers"] == ["casual", "polite"]  # ADR 036
    assert by_id["free_conversation"]["registers"] == ["casual", "polite"]
    assert by_id["work_school"]["registers"] == ["polite", "formal"]
    assert all(s["default_register"] == s["registers"][0] for s in items)


async def test_create_records_scenario_register_and_profile_level(api: httpx.AsyncClient) -> None:
    s = await _create(api, scenario="work_school", register="formal")
    assert {k: s[k] for k in ("scenario", "register", "skill_level", "status", "turn_count", "ended_at")} == {
        "scenario": "work_school",
        "register": "formal",
        "skill_level": "beginner",
        "status": "active",
        "turn_count": 0,
        "ended_at": None,
    }
    fetched = (await api.get(f"/api/v1/sessions/{s['id']}")).json()
    assert fetched == s


async def test_register_defaults_to_scenario_default(api: httpx.AsyncClient) -> None:
    assert (await _create(api, scenario="free_conversation"))["register"] == "casual"


async def test_preferences_apply_to_newly_started_sessions_only(api: httpx.AsyncClient) -> None:
    before = await _create(api)
    await api.patch("/api/v1/me/preferences", json={"skill_level": "advanced"})
    after = await _create(api)
    assert after["skill_level"] == "advanced"
    assert (await api.get(f"/api/v1/sessions/{before['id']}")).json()["skill_level"] == "beginner"


@pytest.mark.parametrize(
    "body",
    [
        {"scenario": "space_station"},
        {"scenario": "restaurant", "register": "casual"},  # not offered for restaurant
        {"scenario": "restaurant", "register": "rude"},
        {"register": "polite"},
        {"scenario": "restaurant", "owner_user_id": str(uuid.uuid4())},
    ],
)
async def test_create_rejects_invalid(api: httpx.AsyncClient, body: dict[str, object]) -> None:
    assert (await api.post("/api/v1/sessions", json=body)).status_code == 422
    assert (await api.get("/api/v1/sessions")).json()["items"] == []


async def test_list_newest_first_with_limit(api: httpx.AsyncClient) -> None:
    ids = [(await _create(api))["id"] for _ in range(3)]
    listed = [s["id"] for s in (await api.get("/api/v1/sessions")).json()["items"]]
    assert listed == list(reversed(ids))
    assert len((await api.get("/api/v1/sessions?limit=2")).json()["items"]) == 2
    assert (await api.get("/api/v1/sessions?limit=0")).status_code == 422


async def test_full_lifecycle(api: httpx.AsyncClient) -> None:
    sid = (await _create(api))["id"]
    paused = (await api.post(f"/api/v1/sessions/{sid}/pause")).json()
    assert paused["status"] == "paused"
    assert (await api.post(f"/api/v1/sessions/{sid}/resume")).json()["status"] == "active"
    ended = (await api.post(f"/api/v1/sessions/{sid}/end")).json()
    assert ended["status"] == "ended"
    assert ended["ended_at"] is not None
    # Ended sessions remain readable (FR-004).
    assert (await api.get(f"/api/v1/sessions/{sid}")).json()["status"] == "ended"


async def test_end_from_paused(api: httpx.AsyncClient) -> None:
    sid = (await _create(api))["id"]
    await api.post(f"/api/v1/sessions/{sid}/pause")
    assert (await api.post(f"/api/v1/sessions/{sid}/end")).json()["status"] == "ended"


@pytest.mark.parametrize("action", ["pause", "resume", "end"])
async def test_repeating_an_action_is_idempotent(api: httpx.AsyncClient, action: str) -> None:
    sid = (await _create(api))["id"]
    if action == "resume":
        await api.post(f"/api/v1/sessions/{sid}/pause")
    first = await api.post(f"/api/v1/sessions/{sid}/{action}")
    second = await api.post(f"/api/v1/sessions/{sid}/{action}")
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()


@pytest.mark.parametrize("action", ["pause", "resume"])
async def test_ended_session_cannot_be_reopened(api: httpx.AsyncClient, action: str) -> None:
    sid = (await _create(api))["id"]
    await api.post(f"/api/v1/sessions/{sid}/end")
    r = await api.post(f"/api/v1/sessions/{sid}/{action}")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "invalid_transition"
    assert (await api.get(f"/api/v1/sessions/{sid}")).json()["status"] == "ended"


async def test_resume_active_is_noop(api: httpx.AsyncClient) -> None:
    sid = (await _create(api))["id"]
    assert (await api.post(f"/api/v1/sessions/{sid}/resume")).json()["status"] == "active"


async def test_unknown_and_malformed_ids(api: httpx.AsyncClient) -> None:
    missing = uuid.uuid4()
    r = await api.get(f"/api/v1/sessions/{missing}")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    assert (await api.post(f"/api/v1/sessions/{missing}/end")).status_code == 404
    assert (await api.get("/api/v1/sessions/not-a-uuid")).status_code == 422


async def test_lifecycle_requires_trusted_origin(api: httpx.AsyncClient) -> None:
    sid = (await _create(api))["id"]
    evil = {"Origin": "https://evil.example"}
    assert (await api.post("/api/v1/sessions", json={"scenario": "travel"}, headers=evil)).status_code == 403
    assert (await api.post(f"/api/v1/sessions/{sid}/end", headers=evil)).status_code == 403
    assert (await api.get(f"/api/v1/sessions/{sid}")).json()["status"] == "active"


async def test_queries_are_owner_scoped(api: httpx.AsyncClient, migrated_db_url: str) -> None:
    """Data of another (future, authenticated) user is invisible to the demo user.

    Not a security guarantee while authentication is deferred (ADR 002); it checks
    that repositories filter by owner so enabling auth later stays a local change.
    """
    mine = (await _create(api))["id"]
    with psycopg.connect(migrated_db_url.replace("postgresql+psycopg://", "postgresql://", 1)) as conn:
        other = conn.execute(
            "INSERT INTO users (oidc_issuer, oidc_subject) VALUES ('https://idp.invalid', 'x') RETURNING id"
        ).fetchone()
        assert other is not None
        row = conn.execute(
            "INSERT INTO sessions (owner_user_id, scenario, register, skill_level) "
            "VALUES (%s, 'travel', 'polite', 'beginner') RETURNING id",
            (other[0],),
        ).fetchone()
        assert row is not None
        theirs = row[0]
    assert [s["id"] for s in (await api.get("/api/v1/sessions")).json()["items"]] == [mine]
    assert (await api.get(f"/api/v1/sessions/{theirs}")).status_code == 404
    assert (await api.post(f"/api/v1/sessions/{theirs}/end")).status_code == 404


async def test_deleting_sessions_are_hidden(api: httpx.AsyncClient, migrated_db_url: str) -> None:
    sid = (await _create(api))["id"]
    with psycopg.connect(migrated_db_url.replace("postgresql+psycopg://", "postgresql://", 1)) as conn:
        conn.execute(
            "UPDATE sessions SET status = 'deleting', deletion_requested_at = now() WHERE id = %s", (sid,)
        )
    assert (await api.get(f"/api/v1/sessions/{sid}")).status_code == 404
    assert (await api.get("/api/v1/sessions")).json()["items"] == []


async def test_concurrent_transitions_stay_consistent(api: httpx.AsyncClient) -> None:
    """Row lock serializes racing actions: never a 500, final state is a valid outcome."""
    import asyncio

    sid = (await _create(api))["id"]
    responses = await asyncio.gather(
        *(api.post(f"/api/v1/sessions/{sid}/{a}") for a in ("pause", "end", "pause", "end"))
    )
    assert {r.status_code for r in responses} <= {200, 409}
    final = (await api.get(f"/api/v1/sessions/{sid}")).json()
    assert final["status"] == "ended"
    assert final["ended_at"] is not None


async def test_timestamps_are_utc(api: httpx.AsyncClient) -> None:
    s = await _create(api)
    assert str(s["created_at"]).endswith(("Z", "+00:00"))


async def test_list_shows_where_the_partner_last_was(api: httpx.AsyncClient, migrated_db_url: str) -> None:
    """For the session's picture (ADR 022): the partner's place in the latest scene version."""
    sid = (await _create(api))["id"]
    place = '{"ja": "駅のホーム", "en": "A station platform"}'
    with psycopg.connect(migrated_db_url.replace("postgresql+psycopg://", "postgresql://", 1)) as conn:
        conn.execute(
            "UPDATE scene_states SET state = jsonb_set(state, '{setting}', "
            "jsonb_build_object('learner', %s::jsonb, 'partner', %s::jsonb)) WHERE session_id = %s",
            (place, place, sid),
        )
    items = (await api.get("/api/v1/sessions")).json()["items"]
    assert items[0]["place"] == {"ja": "駅のホーム", "en": "A station platform"}
