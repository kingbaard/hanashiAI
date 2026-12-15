"""Storytelling sessions (ADR 036): the listener partner, ideas for a story, and the story review
after the session. Fake analysis model: this proves the wiring and the quote check, not the
quality of the review."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from app.domain.setup import SessionSetup
from app.prompts.conversation import system_prompt
from app.providers.types import ConversationContext
from tests.conftest import drain
from tests.test_analysis import _say
from tests.test_session_summary import _edit


def test_the_partner_listens_to_the_learners_topic() -> None:
    context = ConversationContext(
        scenario="storytelling",
        target_register="casual",
        skill_level="beginner",
        learner_text="",
        learner_text_source="confirmed",
        setup=SessionSetup(story="財布をなくした話"),
    )
    prompt = system_prompt(context)
    assert '"財布をなくした話"' in prompt and "you mostly listen" in prompt
    assert "don't tell a story of your own" in prompt
    other = system_prompt(context.model_copy(update={"scenario": "free_conversation"}))
    assert "you mostly listen" not in other


@pytest.mark.db
async def test_storytelling_is_a_scenario_with_ideas(api: httpx.AsyncClient) -> None:
    scenarios = (await api.get("/api/v1/scenarios")).json()["items"]
    assert "storytelling" in {s["id"] for s in scenarios}
    ideas = (await api.get("/api/v1/story-prompts")).json()["items"]
    assert len(ideas) >= 20 and all(i["en"] and i["ja"] for i in ideas)


async def _story_session(api: httpx.AsyncClient, topic: str | None = "道に迷った話") -> str:
    body: dict[str, Any] = {"scenario": "storytelling", "register": "casual"}
    if topic:
        body["setup"] = {"story": topic}
    r = await api.post("/api/v1/sessions", json=body)
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


@pytest.mark.db
async def test_the_story_is_reviewed_after_the_session(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _story_session(api)
    url = f"/api/v1/sessions/{sid}/story"
    assert (await api.get(url)).json()["state"] == "waiting"
    assert (await api.post(f"{url}/again")).status_code == 409  # not ended
    first = await _say(api, sid, "先週、京都で道に迷っちゃったんだ。")
    await drain(job_ctx, "voice")
    await _say(api, sid, "それで、知らないおばあさんが駅まで連れて行ってくれたの。")
    await drain(job_ctx, "voice")
    assert (await api.post(f"/api/v1/sessions/{sid}/end")).status_code == 200
    assert (await api.get(url)).json()["state"] == "pending"
    await drain(job_ctx, "analysis")

    review = (await api.get(url)).json()
    assert review["state"] == "ready" and review["topic"] == "道に迷った話"
    assert review["story"] == [
        "先週、京都で道に迷っちゃったんだ。",
        "それで、知らないおばあさんが駅まで連れて行ってくれたの。",
    ]
    assert review["polished"] == "".join(review["story"])  # the fixture joins the lines
    assert [(t["quote"], t["turn_id"]) for t in review["tips"]] == [("先週、京都で", first)]
    assert review["dropped"] == 1 and not review["stale"] and review["is_fixture"]
    inputs = job_ctx.providers.analysis.story_inputs[-1]
    assert inputs.topic == "道に迷った話" and inputs.turns[0].startswith("R1 Learner: 先週")

    await _edit(api, first, "先週、大阪で道に迷っちゃったんだ。")
    assert (await api.get(url)).json()["stale"]
    assert (await api.post(f"{url}/again", headers={"Origin": "https://evil.example"})).status_code == 403
    assert (await api.post(f"{url}/again")).json()["state"] == "pending"
    await drain(job_ctx, "analysis")
    again = (await api.get(url)).json()
    assert again["state"] == "ready" and not again["stale"]


@pytest.mark.db
async def test_too_little_story_is_not_reviewed(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _story_session(api, topic=None)
    await _say(api, sid, "えっと。")
    await drain(job_ctx, "voice")
    await api.post(f"/api/v1/sessions/{sid}/end")
    asked = len(job_ctx.providers.analysis.story_inputs)
    await drain(job_ctx, "analysis")
    assert (await api.get(f"/api/v1/sessions/{sid}/story")).json()["state"] == "too_short"
    assert len(job_ctx.providers.analysis.story_inputs) == asked  # no model call


@pytest.mark.db
async def test_other_scenarios_have_no_story(api: httpx.AsyncClient) -> None:
    r = await api.post("/api/v1/sessions", json={"scenario": "free_conversation"})
    sid = r.json()["id"]
    r = await api.get(f"/api/v1/sessions/{sid}/story")
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_storytelling"
    assert (await api.get(f"/api/v1/sessions/{uuid.uuid4()}/story")).status_code == 404


def test_a_tip_must_quote_the_learner_and_show_a_better_way() -> None:
    from app.providers.types import StoryTip
    from app.services.story import check_tips

    turn = uuid.uuid4()
    learner = [(turn, "先週、京都で道に迷っちゃった。")]
    tips = (
        StoryTip(
            kind="tense", tip="ok", quote="京都で 道に", better="京都で道に迷ってしまった"
        ),  # spacing ignored
        StoryTip(kind="other", tip="Never said.", quote="大阪で", better="x"),
        StoryTip(kind="tense", tip="You did well.", quote="", better=""),  # praise, no advice
        StoryTip(kind="made-up", tip="Whole story.", quote="", better="それで、"),
    )
    kept, dropped = check_tips(tips, learner)
    assert dropped == 1
    assert [(t["quote"], t["turn_id"], t["kind"]) for t in kept] == [
        ("京都で 道に", str(turn), "tense"),
        ("", None, "other"),
    ]
