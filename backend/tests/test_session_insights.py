"""M7: session-wide analyses, vocabulary and grammar constructions for the workspace tabs.

The grammar detector runs on real Sudachi output (no model). The endpoints run on the fake
providers: they prove spans, scoping and revision handling, not linguistic quality.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.analysis.grammar_patterns import find_patterns
from app.text.tokens import morphemes
from tests.conftest import drain
from tests.test_analysis import _say, _session


def _found(text: str) -> list[tuple[str, str]]:
    return [(m.pattern.id, m.surface) for m in find_patterns(morphemes(text))]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("友達と映画を見ました。", [("masu-past", "見ました")]),
        ("一緒に行きませんか。", [("masen-ka", "行きませんか"), ("masen", "行きません")]),
        ("日本に行きたいです。", [("tai", "行きたい")]),
        ("今、本を読んでいます。", [("te-iru", "読んでい")]),
        ("ここに名前を書いてください。", [("te-kudasai", "書いてください")]),
        ("写真を撮ってもいいですか。", [("te-mo-ii", "撮ってもいい")]),
        ("寿司を食べたことがあります。", [("ta-koto-ga-aru", "食べたことがあり")]),
        ("泳ぐことができます。", [("koto-ga-dekiru", "泳ぐことができ")]),
        ("食べなければなりません。", [("nakereba-naranai", "食べなければなり"), ("masen", "なりません")]),
        ("日本語が話せると思います。", [("to-omou", "と思い")]),
        ("雨だから、行かない。", [("kara-reason", "から")]),
        ("高いけど、買いました。", [("kedo", "けど"), ("masu-past", "買いました")]),
        ("東京は大阪より大きいです。", [("yori", "より")]),
        ("行きましょう。", [("mashou", "行きましょう")]),
        ("明日は雨でしょう。", [("deshou", "でしょう")]),
        ("美味しかったです。", [("adj-past", "美味しかった")]),
    ],
)
def test_patterns_are_found_at_exact_spans(text: str, expected: list[tuple[str, str]]) -> None:
    assert _found(text) == expected
    for m in find_patterns(morphemes(text)):
        assert "".join(list(text)[m.start_cp : m.end_cp]) == m.surface


def test_no_pattern_is_claimed_without_its_morphemes() -> None:
    assert _found("こんにちは。") == []
    assert _found("駅から歩きます。") == []  # から here marks a starting point, not a reason
    assert _found("昨日見た。") == []  # plain past is not in the catalogue


def test_offsets_are_code_points_after_non_bmp_characters() -> None:
    text = "😀映画を見ました。"
    [m] = find_patterns(morphemes(text))
    assert (m.start_cp, m.end_cp) == (4, 8) and list(text)[4:8] == list("見ました")


async def _conversation(api: httpx.AsyncClient, ctx: Any, *texts: str) -> tuple[str, list[str]]:
    sid = await _session(api)
    tids = []
    for text in texts:
        tids.append(await _say(api, sid, text))
        await drain(ctx, "voice")
    return sid, tids


@pytest.mark.db
async def test_session_analyses_follow_current_revisions(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid, (first, second) = await _conversation(
        api, job_ctx, "昨日、友達に映画を見ました。", "マンションに住んでいます。"
    )
    body = (await api.get(f"/api/v1/sessions/{sid}/analyses")).json()
    assert [r["turn_id"] for r in body["replies"]] == [first, second]  # learner replies only
    assert {r["state"] for r in body["replies"]} == {"pending"}

    await drain(job_ctx, "analysis")
    replies = (await api.get(f"/api/v1/sessions/{sid}/analyses")).json()["replies"]
    assert [r["state"] for r in replies] == ["completed", "completed"]
    assert [i["suggestion"] for i in replies[0]["items"] if i["disposition"] == "correction"] == ["と"]

    # Editing the first reply: its old findings disappear from the session view at once.
    r = await api.patch(
        f"/api/v1/turns/{first}/transcript",
        json={"text": "昨日、友達と映画を見ました。", "action": "edit", "expected_revision_no": 1},
    )
    assert r.status_code == 200, r.text
    replies = (await api.get(f"/api/v1/sessions/{sid}/analyses")).json()["replies"]
    assert (replies[0]["state"], replies[0]["revision_no"], replies[0]["items"]) == ("stale", 2, [])
    assert replies[1]["state"] == "completed"


@pytest.mark.db
async def test_vocabulary_lists_content_words_with_spans_and_dictionary(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    sid, (first, second) = await _conversation(
        api, job_ctx, "新しいアプリを使っています。", "アプリで橋を見ました。"
    )
    body = (await api.get(f"/api/v1/sessions/{sid}/vocabulary")).json()
    assert body["provenance"]["is_fixture"] is True
    by_lemma = {i["lemma"]: i for i in body["items"]}
    assert "を" not in by_lemma and "ます" not in by_lemma  # particles and auxiliaries left out

    apuri = by_lemma["アプリ"]
    assert [(o["turn_id"], o["start_cp"], o["end_cp"]) for o in apuri["occurrences"]] == [
        (first, 3, 6),
        (second, 0, 3),
    ]
    assert apuri["entry"]["entry_id"] == "fixture:apuri" and apuri["other_candidates"] == 0

    hashi = by_lemma["橋"]
    assert hashi["reading"] == "はし" and hashi["entry"]["entry_id"] == "fixture:hashi-bridge"
    miru = by_lemma["見る"]
    assert miru["occurrences"][0]["surface"] == "見ました"
    assert by_lemma["使う"]["entry"] is None  # not in the fixture dictionary: shown as no entry


@pytest.mark.db
async def test_grammar_links_constructions_to_current_spans(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid, (first, second) = await _conversation(api, job_ctx, "映画を見ました。", "一緒に行きたいです。")
    body = (await api.get(f"/api/v1/sessions/{sid}/grammar")).json()
    assert body["detector"] == "grammar-patterns-1"
    uses = {p["id"]: p["occurrences"] for p in body["patterns"]}
    assert [(o["turn_id"], o["surface"], o["revision_no"]) for o in uses["masu-past"]] == [
        (first, "見ました", 1)
    ]
    assert [o["turn_id"] for o in uses["tai"]] == [second]

    r = await api.patch(
        f"/api/v1/turns/{first}/transcript",
        json={"text": "映画を見ます。", "action": "edit", "expected_revision_no": 1},
    )
    assert r.status_code == 200, r.text
    uses = {p["id"]: p for p in (await api.get(f"/api/v1/sessions/{sid}/grammar")).json()["patterns"]}
    assert "masu-past" not in uses  # computed from the current revision only


@pytest.mark.db
async def test_session_views_are_owner_scoped_and_404_for_unknown(api: httpx.AsyncClient) -> None:
    import uuid

    for view in ("analyses", "vocabulary", "grammar"):
        r = await api.get(f"/api/v1/sessions/{uuid.uuid4()}/{view}")
        assert r.status_code == 404, view
