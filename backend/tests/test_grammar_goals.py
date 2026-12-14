"""Grammar goals for a session (ADR 035): chosen at the start, met by the detector, hinted to the
partner while unmet, counted as a review at the end. Fake partner: wiring, not steering quality."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.providers.fake import FakeConversationModel
from tests.conftest import drain
from tests.test_analysis import _say, with_providers


async def _goal_session(api: httpx.AsyncClient, goals: list[str]) -> httpx.Response:
    return await api.post("/api/v1/sessions", json={"scenario": "free_conversation", "grammar_goals": goals})


@pytest.mark.db
async def test_only_checkable_catalogue_points_can_be_goals(api: httpx.AsyncClient) -> None:
    assert (await _goal_session(api, ["no-such-point"])).status_code == 422
    assert (await _goal_session(api, ["nagara"])).status_code == 422  # no detector pattern
    assert (await _goal_session(api, ["tai", "te-iru", "nakereba"])).status_code == 422  # too many


@pytest.mark.db
async def test_a_goal_is_hinted_until_used_then_counted_once_at_the_end(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    from app.domain.grammar_catalog import CATALOG

    point = next(p for p in CATALOG if p.pattern is not None)
    r = await _goal_session(api, [point.id])
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert r.json()["grammar_goals"] == [point.id]
    lists = (await api.get("/api/v1/study/lists")).json()["items"]
    grammar = next(x["id"] for x in lists if x["kind"] == "grammar")
    saved = await api.post(
        "/api/v1/study/items", json={"list_id": grammar, "entry_id": point.id, "sense_index": 1}
    )
    assert saved.status_code == 201, saved.text
    partner = FakeConversationModel("fake-conversation")
    ctx = with_providers(job_ctx, conversation=partner)

    await _say(api, sid, "こんにちは。")
    await drain(ctx, "voice")
    assert [g.label for g in partner.inputs[-1].grammar_goals] == [point.label]
    scene = (await api.get(f"/api/v1/sessions/{sid}/scene")).json()
    assert scene["grammar_goals"][0]["met_turn_id"] is None

    used = await _say(api, sid, point.example)
    await drain(ctx, "voice")
    scene = (await api.get(f"/api/v1/sessions/{sid}/scene")).json()
    assert scene["grammar_goals"][0]["met_turn_id"] == used
    await _say(api, sid, "そうですね。")
    await drain(ctx, "voice")
    assert partner.inputs[-1].grammar_goals == ()  # met: no longer hinted

    assert (await api.post(f"/api/v1/sessions/{sid}/end")).status_code == 200
    assert (await api.post(f"/api/v1/sessions/{sid}/end")).status_code == 200  # counts nothing more
    items = (await api.get(f"/api/v1/study/lists/{grammar}/items")).json()["items"]
    assert [i["reviews"] for i in items if i["id"] == saved.json()["id"]] == [1]
