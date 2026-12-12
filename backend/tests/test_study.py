"""Study lists, flashcards and words to study after a session (ADR 032). Fake providers and the
fixture dictionary: these prove checking, storing, scheduling and scoping, not the model's taste."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.db.models import StudyList, StudyReview, User
from app.domain import study as schedule
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.types import StudySuggestionInput, StudySuggestionOutput, SuggestedWord
from tests.conftest import drain
from tests.test_analysis import _say, _session

pytestmark = pytest.mark.db

EVIL = {"Origin": "https://evil.example"}


def test_the_schedule_gives_longer_intervals_for_easier_ratings() -> None:
    now = datetime.now(UTC)
    card = schedule.new_card(now)
    first = schedule.intervals(card, now)
    assert first["again"] < first["hard"] < first["good"] < first["easy"]
    later = schedule.review(card, "good", now)
    assert schedule.due_at(later) == now + first["good"] and not schedule.is_new(later)


async def _my_words(api: httpx.AsyncClient) -> str:
    r = await api.get("/api/v1/study/lists")
    assert r.status_code == 200, r.text
    first, grammar = r.json()["items"]
    assert (first["name"], first["kind"], first["total"]) == ("My words", "vocabulary", 0)
    assert (grammar["name"], grammar["kind"]) == ("My grammar", "grammar")
    return str(first["id"])


async def _add(api: httpx.AsyncClient, list_id: str, **extra: Any) -> httpx.Response:
    return await api.post(
        "/api/v1/study/items",
        json={"list_id": list_id, "entry_id": "fixture:taberu", "sense_index": 1, **extra},
    )


async def test_lists_can_be_made_renamed_and_deleted(api: httpx.AsyncClient) -> None:
    await _my_words(api)
    r = await api.post("/api/v1/study/lists", json={"name": "Restaurant"})
    assert r.status_code == 201 and r.json()["kind"] == "vocabulary"
    list_id = r.json()["id"]
    assert (await api.post("/api/v1/study/lists", json={"name": "Restaurant"})).status_code == 409
    assert (await api.post("/api/v1/study/lists", json={"name": "X"}, headers=EVIL)).status_code == 403
    r = await api.patch(f"/api/v1/study/lists/{list_id}", json={"name": "Food"})
    assert r.status_code == 200 and r.json()["name"] == "Food"
    assert (await api.patch(f"/api/v1/study/lists/{list_id}", json={"name": "My words"})).status_code == 409
    assert (await api.delete(f"/api/v1/study/lists/{list_id}")).status_code == 204
    assert [x["name"] for x in (await api.get("/api/v1/study/lists")).json()["items"]] == [
        "My words",
        "My grammar",
    ]


async def test_a_saved_word_keeps_the_dictionary_sense_and_its_sentence(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    list_id = await _my_words(api)
    sid = await _session(api)
    tid = await _say(api, sid, "毎日ご飯を食べます。")
    r = await _add(api, list_id, source_turn_id=tid)
    assert r.status_code == 201, r.text
    item = r.json()
    assert (item["expression"], item["reading"], item["meaning"]) == ("食べる", "たべる", "to eat")
    assert item["source_sentence"] == "毎日ご飯を食べます。" and item["source_session_id"] == sid
    assert [x["reading"] for x in item["ruby"] if x["reading"]] == ["た"]
    assert (await _add(api, list_id)).json()["error"]["code"] == "already_in_list"
    r = await api.post(
        "/api/v1/study/items", json={"list_id": list_id, "entry_id": "fixture:taberu", "sense_index": 9}
    )
    assert r.status_code == 404 and r.json()["error"]["code"] == "unknown_entry"
    assert (await api.get(f"/api/v1/study/lists/{list_id}/items")).json()["items"][0]["id"] == item["id"]
    lists = (await api.get("/api/v1/study/lists")).json()["items"]
    assert (lists[0]["total"], lists[0]["new"], lists[0]["due"]) == (1, 1, 0)

    # Deleting the session keeps the word but not the learner's sentence (FR-100).
    assert (await api.delete(f"/api/v1/sessions/{sid}")).status_code == 204
    await drain(job_ctx, "analysis")
    [kept] = (await api.get(f"/api/v1/study/lists/{list_id}/items")).json()["items"]
    assert kept["expression"] == "食べる" and kept["source_sentence"] is None
    assert kept["source_session_id"] is None


async def test_reviewing_reschedules_once_per_answer(api: httpx.AsyncClient, job_ctx: Any) -> None:
    list_id = await _my_words(api)
    item_id = (await _add(api, list_id)).json()["id"]
    queue = (await api.get("/api/v1/study/review")).json()
    assert queue["due_total"] == 1
    [card] = queue["items"]
    assert card["intervals"]["again"] < card["intervals"]["good"] < card["intervals"]["easy"]

    answer = {"rating": "good", "client_review_id": str(uuid.uuid4())}
    url = f"/api/v1/study/items/{item_id}/review"
    assert (await api.post(url, json=answer, headers=EVIL)).status_code == 403
    first = (await api.post(url, json=answer)).json()
    again = (await api.post(url, json=answer)).json()  # a retried request
    assert first["item"]["reviews"] == again["item"]["reviews"] == 1
    assert first["item"]["due_at"] == again["item"]["due_at"]
    due = datetime.fromisoformat(first["item"]["due_at"])
    assert timedelta(minutes=9) < due - datetime.now(UTC) <= timedelta(minutes=10)
    assert (await api.get("/api/v1/study/review")).json()["due_total"] == 0
    async with job_ctx.sessionmaker() as db:
        assert len((await db.scalars(select(StudyReview))).all()) == 1


async def test_another_learners_lists_are_out_of_reach(api: httpx.AsyncClient, job_ctx: Any) -> None:
    await _my_words(api)
    async with job_ctx.sessionmaker() as db:
        other = User(is_demo=False, oidc_issuer="https://issuer.test", oidc_subject="someone-else")
        db.add(other)
        await db.flush()
        theirs = StudyList(owner_user_id=other.id, kind="vocabulary", name="Theirs")
        db.add(theirs)
        await db.commit()
        their_id = str(theirs.id)
    assert (await api.get(f"/api/v1/study/lists/{their_id}/items")).status_code == 404
    assert (await _add(api, their_id)).status_code == 404
    assert (await api.delete(f"/api/v1/study/lists/{their_id}")).status_code == 404
    assert (await api.get("/api/v1/study/review", params={"list_id": their_id})).status_code == 404
    assert "Theirs" not in [x["name"] for x in (await api.get("/api/v1/study/lists")).json()["items"]]


async def _ended(api: httpx.AsyncClient, job_ctx: Any, *lines: str) -> str:
    sid = await _session(api)
    for line in lines:
        await _say(api, sid, line)
        await drain(job_ctx, "voice")
    r = await api.get(f"/api/v1/sessions/{sid}/study-suggestions")
    assert r.json()["state"] == "none"
    assert (await api.post(f"/api/v1/sessions/{sid}/study-suggestions")).status_code == 409
    assert (await api.post(f"/api/v1/sessions/{sid}/end")).status_code == 200
    return sid


async def test_words_to_study_are_suggested_after_a_session(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _ended(api, job_ctx, "マンションに住んでいます。", "アプリで予約しました。")
    assert (await api.get(f"/api/v1/sessions/{sid}/study-suggestions")).json()["state"] == "pending"
    await drain(job_ctx, "analysis")
    found = (await api.get(f"/api/v1/sessions/{sid}/study-suggestions")).json()
    assert found["state"] == "ready" and found["is_fixture"] and found["dropped"] == 0
    words = [i for i in found["items"] if i["kind"] == "vocabulary"]
    assert [(i["expression"], i["meaning"]) for i in words] == [
        ("マンション", "apartment building; condominium"),  # the dictionary's glosses, not the model's
        ("アプリ", "app; application software"),
    ]
    first = words[0]
    assert first["source_sentence"] == "マンションに住んでいます。" and first["saved_in"] == []
    context: StudySuggestionInput = job_ctx.providers.analysis.study_inputs[-1]
    assert context.turns[0] == "R1 Learner: マンションに住んでいます。" and context.turns[1].startswith(
        "P1 Partner: "
    )

    list_id = (await api.get("/api/v1/study/lists")).json()["items"][0]["id"]
    r = await api.post(
        "/api/v1/study/items",
        json={
            "list_id": list_id,
            "entry_id": first["entry_id"],
            "sense_index": first["sense_index"],
            "source_turn_id": first["source_turn_id"],
            "note": "Fixture reason.",
        },
    )
    assert r.status_code == 201 and r.json()["source_sentence"] == "マンションに住んでいます。"
    again = (await api.get(f"/api/v1/sessions/{sid}/study-suggestions")).json()
    assert again["items"][0]["saved_in"] == [list_id]


async def test_words_not_in_the_session_or_the_dictionary_are_dropped(
    api: httpx.AsyncClient, job_ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    analysis = job_ctx.providers.analysis

    async def proposes(context: StudySuggestionInput) -> StudySuggestionOutput:
        words = [
            SuggestedWord(word="マンション", reading="まんしょん", meaning="condo", reason="r", turn="R1"),
            SuggestedWord(
                word="ドラゴン", reading="どらごん", meaning="dragon", reason="never said", turn="R1"
            ),
            SuggestedWord(
                word="住む", reading="すむ", meaning="to live", reason="not in dictionary", turn="R1"
            ),
            SuggestedWord(
                word="マンション", reading="まんしょん", meaning="condo", reason="twice", turn="R1"
            ),
        ]
        return StudySuggestionOutput(words=tuple(words), provider="fake", model_id="m", prompt_version="p")

    monkeypatch.setattr(analysis, "suggest_study", proposes)
    sid = await _ended(api, job_ctx, "マンションに住んでいます。")
    await drain(job_ctx, "analysis")
    found = (await api.get(f"/api/v1/sessions/{sid}/study-suggestions")).json()
    assert [i["expression"] for i in found["items"] if i["kind"] == "vocabulary"] == ["マンション"]
    assert found["items"][0]["sense_index"] == 1 and found["dropped"] == 3


async def test_a_failure_is_shown_and_can_be_retried(
    api: httpx.AsyncClient, job_ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    analysis = job_ctx.providers.analysis

    async def down(context: StudySuggestionInput) -> StudySuggestionOutput:
        raise ProviderError(ProviderErrorCode.TIMEOUT, role="analysis", provider="fake", message="slow")

    monkeypatch.setattr(analysis, "suggest_study", down)
    sid = await _ended(api, job_ctx, "アプリで予約しました。")
    await drain(job_ctx, "analysis")
    assert (await api.get(f"/api/v1/sessions/{sid}/study-suggestions")).json()["state"] == "failed"
    monkeypatch.undo()
    r = await api.post(f"/api/v1/sessions/{sid}/study-suggestions")
    assert r.status_code == 202 and r.json()["state"] == "pending"
    await drain(job_ctx, "analysis")
    found = (await api.get(f"/api/v1/sessions/{sid}/study-suggestions")).json()
    assert found["state"] == "ready"
    assert [i["expression"] for i in found["items"] if i["kind"] == "vocabulary"] == ["アプリ"]
