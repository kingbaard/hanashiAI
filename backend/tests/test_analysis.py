"""M6: reply analysis — verification, loanword policy cases, storage and the analysis API.

Everything here runs on the deterministic fake analyzer (fixtures in app/providers/fake). These
tests prove the pipeline (what is stored, withheld, shown and when), not the linguistic quality
of a real model; that needs the native-reviewed benchmark (IMPLEMENTATION_PLAN M6 quality gate).
"""

from __future__ import annotations

import dataclasses
import uuid
from typing import Any

import httpx
import pytest

from app.analysis.lexical import find_candidates, is_candidate
from app.analysis.verify import verify_output
from app.providers.errors import ProviderErrorCode
from app.providers.fake import FakeAnalysisModel, FakeDictionaryProvider
from app.providers.types import (
    CategoryAssessment,
    DictionaryRef,
    FeedbackItem,
    ReplyAnalysisInput,
    ReplyAnalysisOutput,
)
from tests.conftest import drain

FIXTURE_DICT = "fixture-1"


# ------------------------------------------------------------------ helpers


def _item(category: str = "grammar", **kw: Any) -> FeedbackItem:
    base: dict[str, Any] = {
        "id": "model-id",
        "category": category,
        "disposition": "correction",
        "verification_state": "accepted",
        "original_text": "に",
        "suggestion": "と",
        "explanation": "particle",
    }
    return FeedbackItem.model_validate({**base, **kw})


def _output(**categories: tuple[FeedbackItem, ...]) -> ReplyAnalysisOutput:
    def assessment(name: str) -> CategoryAssessment:
        items = categories.get(name, ())
        return CategoryAssessment(status="issues_found" if items else "ok", rationale=name, items=items)

    return ReplyAnalysisOutput.model_validate(
        {
            "grammar": assessment("grammar"),
            "naturalness": assessment("naturalness"),
            "register": assessment("register"),
            "loanword_usage": assessment("loanword_usage"),
            "provider": "test",
            "model_id": "test",
            "prompt_version": "p",
            "schema_version": "s",
        }
    )


TEXT = "昨日、友達に映画を見ました。"


def _verify(text: str = TEXT, **categories: tuple[FeedbackItem, ...]) -> ReplyAnalysisOutput:
    candidates = find_candidates(text, FakeDictionaryProvider())
    return verify_output(_output(**categories), text, candidates, FIXTURE_DICT)


# ----------------------------------------------------------- verification


def test_verified_span_is_kept_and_ids_are_reassigned() -> None:
    out = _verify(grammar=(_item(start_cp=5, end_cp=6), _item(start_cp=5, end_cp=6, id="model-id")))
    assert [(i.id, i.verification_state, i.start_cp) for i in out.grammar.items] == [
        ("grammar-1", "accepted", 5),
        ("grammar-2", "accepted", 5),
    ]
    assert out.grammar.status == "issues_found" and out.grammar.items[0].verification_note is None


def test_missing_or_wrong_span_is_repaired_from_the_quote() -> None:
    out = _verify(grammar=(_item(), _item(start_cp=0, end_cp=1)))
    assert [(i.start_cp, i.end_cp, i.verification_state) for i in out.grammar.items] == [
        (5, 6, "accepted"),
        (5, 6, "accepted"),
    ]
    assert out.grammar.items[1].verification_note == "Position corrected to match the quoted words."


def test_nearest_occurrence_wins_and_offsets_are_code_points() -> None:
    text = "😀にほんにいます。"  # 😀 is one code point (two UTF-16 units)
    out = _verify(text, grammar=(_item(original_text="に", suggestion="で", start_cp=3, end_cp=5),))
    assert (out.grammar.items[0].start_cp, out.grammar.items[0].end_cp) == (4, 5)


def test_fabricated_quote_is_withheld_and_the_category_becomes_uncertain() -> None:
    out = _verify(grammar=(_item(original_text="が", suggestion="を"),))
    item = out.grammar.items[0]
    assert item.verification_state == "abstained" and item.start_cp is None
    assert item.verification_note == "The quoted words are not in this transcript."
    assert out.grammar.status == "uncertain"  # never "issues_found" with nothing to show


def test_dictionary_references_must_have_been_retrieved() -> None:
    text = "新しいアプリを使っています。"
    refs = (
        DictionaryRef(entry_id="fixture:apuri", sense_index=1, dataset_version="made-up"),
        DictionaryRef(entry_id="fixture:apuri", sense_index=9, dataset_version="made-up"),
        DictionaryRef(entry_id="jmdict:0000000", sense_index=1, dataset_version="made-up"),
    )
    item = _item(
        "loanword_usage",
        original_text="アプリ",
        disposition="correct",
        suggestion=None,
        lexical_kind="established_loanword",
        usage_status="appropriate",
        dictionary_refs=refs,
    )
    out = _verify(text, loanword_usage=(item,))
    verified = out.loanword_usage.items[0]
    assert verified.verification_state == "accepted"
    assert [(r.entry_id, r.sense_index, r.dataset_version) for r in verified.dictionary_refs] == [
        ("fixture:apuri", 1, FIXTURE_DICT)
    ]
    assert verified.verification_note == "A dictionary reference that was not looked up was removed."


def test_naturalness_and_register_corrections_become_suggestions() -> None:
    out = _verify(naturalness=(_item("naturalness"),), register=(_item("register"),))
    assert out.naturalness.items[0].disposition == "suggestion"
    assert out.register_.items[0].disposition == "suggestion"
    assert out.naturalness.items[0].verification_state == "accepted"


@pytest.mark.parametrize("suggestion", [None, "に", " に "])
def test_correction_needs_a_different_replacement(suggestion: str | None) -> None:
    out = _verify(grammar=(_item(suggestion=suggestion),))
    assert out.grammar.items[0].verification_state == "abstained"


@pytest.mark.parametrize(
    ("usage_status", "disposition", "kind", "accepted"),
    [
        ("appropriate", "correct", "established_loanword", True),
        ("appropriate", "correction", "established_loanword", False),  # contradiction
        ("uncertain", "uncertain", "false_friend", True),
        ("uncertain", "correction", "false_friend", False),
        ("context_limited", "suggestion", "established_loanword", True),
        ("context_limited", "correction", "established_loanword", False),
        ("meaning_mismatch", "correction", "false_friend", True),
        (None, "correct", "established_loanword", False),
        ("appropriate", "correct", None, False),
    ],
)
def test_loanword_labels_must_agree(
    usage_status: str | None, disposition: str, kind: str | None, accepted: bool
) -> None:
    item = _item(
        "loanword_usage",
        original_text="映画",
        disposition=disposition,
        suggestion="ムービー" if disposition in ("correction", "suggestion") else None,
        usage_status=usage_status,
        lexical_kind=kind,
    )
    out = _verify(loanword_usage=(item,))
    assert (out.loanword_usage.items[0].verification_state == "accepted") is accepted


@pytest.mark.parametrize("state", ["abstained", "disputed"])
def test_model_cannot_accept_what_it_abstained_on_or_claim_disputes(state: str) -> None:
    out = _verify(grammar=(_item(verification_state=state),))
    assert out.grammar.items[0].verification_state == "abstained"
    assert out.grammar.items[0].verification_note


# ------------------------------------------------------- lexical candidates


def test_candidates_are_katakana_and_latin_words_with_their_lookups() -> None:
    fake = FakeDictionaryProvider()
    [apuri] = find_candidates("新しいアプリを使っています。", fake)
    assert (apuri.surface, apuri.start_cp, apuri.end_cp) == ("アプリ", 3, 6)
    assert [e.entry_id for e in apuri.entries] == ["fixture:apuri"]
    [konbini] = find_candidates("コンビニでお弁当を買いました。", fake)
    assert konbini.surface == "コンビニ" and konbini.entries == ()  # no entry: still not an error
    assert [c.surface for c in find_candidates("明日meetingがあります。", fake)] == ["meeting"]
    assert find_candidates("昨日、友達と映画を見ました。", fake) == ()
    assert not is_candidate("ー") and is_candidate("ＡＩ")


# ------------------------------------------------------------ API + worker


def with_providers(ctx: Any, **providers: Any) -> Any:
    return dataclasses.replace(ctx, providers=dataclasses.replace(ctx.providers, **providers))


async def _session(api: httpx.AsyncClient, scenario: str = "free_conversation") -> str:
    r = await api.post("/api/v1/sessions", json={"scenario": scenario})
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


async def _say(api: httpx.AsyncClient, sid: str, text: str) -> str:
    r = await api.post(
        f"/api/v1/sessions/{sid}/turns",
        json={"client_turn_id": str(uuid.uuid4()), "text": text},
        headers={"Idempotency-Key": f"key-{uuid.uuid4()}"},
    )
    assert r.status_code == 202, r.text
    return str(r.json()["turn"]["id"])


async def _analysis(api: httpx.AsyncClient, tid: str) -> dict[str, Any]:
    r = await api.get(f"/api/v1/turns/{tid}/analysis")
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def _analyzed(
    api: httpx.AsyncClient, ctx: Any, text: str, scenario: str = "free_conversation"
) -> dict[str, Any]:
    sid = await _session(api, scenario)
    tid = await _say(api, sid, text)
    await drain(ctx, "voice")
    await drain(ctx, "analysis")
    body = await _analysis(api, tid)
    assert body["state"] == "completed", body
    return body


def _shown(body: dict[str, Any], category: str) -> list[tuple[str, str, str | None]]:
    return [
        (i["disposition"], i["original_text"], i["suggestion"])
        for i in body["items"]
        if i["category"] == category
    ]


def _corrections(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [i for i in body["items"] if i["disposition"] == "correction"]


@pytest.mark.db
async def test_genuine_grammar_error_gets_a_located_correction(api: httpx.AsyncClient, job_ctx: Any) -> None:
    body = await _analyzed(api, job_ctx, TEXT)
    [item] = _corrections(body)
    assert (item["category"], item["original_text"], item["suggestion"]) == ("grammar", "に", "と")
    assert (item["start_cp"], item["end_cp"], body["text"]) == (5, 6, TEXT)
    assert body["assessments"]["grammar"]["status"] == "issues_found"
    assert body["assessments"]["register"]["status"] == "ok"  # independent categories
    prov = body["provenance"]
    assert prov["is_fixture"] and prov["dictionary_version"] == FIXTURE_DICT
    assert prov["schema_version"] == "reply-analysis-1"


@pytest.mark.db
@pytest.mark.parametrize(
    ("text", "word", "refs"),
    [
        ("新しいアプリを使っています。", "アプリ", [("fixture:apuri", 1, FIXTURE_DICT)]),  # AT-20
        ("マンションに住んでいます。", "マンション", [("fixture:manshon", 1, FIXTURE_DICT)]),  # AT-21
        ("コンビニでお弁当を買いました。", "コンビニ", []),  # no entry is not an error (FR-067)
    ],
)
async def test_established_loanwords_are_accepted(
    api: httpx.AsyncClient, job_ctx: Any, text: str, word: str, refs: list[tuple[str, int, str]]
) -> None:
    body = await _analyzed(api, job_ctx, text)
    assert _corrections(body) == [] and body["withheld"] == []
    [item] = body["items"]
    assert (item["original_text"], item["disposition"], item["usage_status"], item["lexical_kind"]) == (
        word,
        "correct",
        "appropriate",
        "established_loanword",
    )
    assert [(r["entry_id"], r["sense_index"], r["dataset_version"]) for r in item["dictionary_refs"]] == refs
    assert body["assessments"]["loanword_usage"]["status"] == "ok"


@pytest.mark.db
async def test_evidence_loanword_depends_on_the_scenario(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """AT-22: 証拠 suggested in casual talk, エビデンス accepted at work; never a grammar error."""
    text = "その話のエビデンスはありますか。"
    casual = await _analyzed(api, job_ctx, text, "free_conversation")
    assert _shown(casual, "loanword_usage") == [("suggestion", "エビデンス", "証拠")]
    assert casual["items"][0]["usage_status"] == "context_limited"
    assert casual["assessments"]["grammar"]["status"] == "ok" and _corrections(casual) == []

    work = await _analyzed(api, job_ctx, text, "work_school")
    assert _shown(work, "loanword_usage") == [("correct", "エビデンス", None)]
    assert work["items"][0]["usage_status"] == "appropriate"


@pytest.mark.db
async def test_valid_alternative_is_a_labelled_suggestion_not_an_error(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    """AT-02: correct grammar coexists with an optional naturalness suggestion."""
    body = await _analyzed(api, job_ctx, "週末は家で休みました。")
    assert body["assessments"]["grammar"]["status"] == "ok"
    assert _shown(body, "grammar") == [] and _corrections(body) == []
    assert _shown(body, "naturalness") == [("suggestion", "休みました", "ゆっくりしました")]


@pytest.mark.db
async def test_uncertain_word_is_uncertain_and_an_edit_withdraws_it(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    """AT-23: no invented judgement, and editing the transcript invalidates the assessment."""
    sid = await _session(api)
    tid = await _say(api, sid, "スマートな人ですね。")
    assert (await _analysis(api, tid))["state"] == "pending"
    await drain(job_ctx, "voice")
    await drain(job_ctx, "analysis")
    body = await _analysis(api, tid)
    assert _shown(body, "loanword_usage") == [("uncertain", "スマート", None)]
    assert body["items"][0]["lexical_kind"] == "false_friend" and _corrections(body) == []

    r = await api.patch(
        f"/api/v1/turns/{tid}/transcript",
        json={"action": "edit", "expected_revision_no": 1, "text": "頭がいい人ですね。"},
    )
    assert r.status_code == 200, r.text
    stale = await _analysis(api, tid)
    assert (stale["state"], stale["revision_no"], stale["items"], stale["assessments"]) == (
        "stale",
        2,
        [],
        None,
    )
    assert stale["text"] == "頭がいい人ですね。"
    await drain(job_ctx, "analysis")
    fresh = await _analysis(api, tid)
    assert (fresh["state"], fresh["revision_no"], fresh["items"]) == ("completed", 2, [])
    assert fresh["assessments"]["grammar"]["status"] == "not_assessed"  # fake has no fixture


class Hallucinating(FakeAnalysisModel):
    """Invents a quote that is not in the text and a dictionary entry that was never looked up."""

    async def analyze_reply(self, context: ReplyAnalysisInput) -> ReplyAnalysisOutput:
        self._enter()
        self.inputs.append(context)
        invented = _item(original_text="猫が", suggestion="猫を", explanation="invented")
        loan = _item(
            "loanword_usage",
            original_text="アプリ",
            disposition="correction",
            suggestion="応用",
            lexical_kind="false_friend",
            usage_status="meaning_mismatch",
            explanation="claims アプリ is not Japanese",
            dictionary_refs=(DictionaryRef(entry_id="jmdict:9999999", sense_index=1, dataset_version="x"),),
        )
        return _output(grammar=(invented,), loanword_usage=(loan,))


@pytest.mark.db
async def test_unsupported_findings_are_withheld_and_stored(api: httpx.AsyncClient, job_ctx: Any) -> None:
    ctx = with_providers(job_ctx, analysis=Hallucinating("hallucinating"))
    body = await _analyzed(api, ctx, "新しいアプリを使っています。")
    assert [i["original_text"] for i in body["withheld"]] == ["猫が"]
    assert body["withheld"][0]["verification_note"] == "The quoted words are not in this transcript."
    assert body["assessments"]["grammar"]["status"] == "uncertain"
    # The loanword claim had a real quote, so it stays visible, but without the invented entry.
    [loan] = body["items"]
    assert loan["dictionary_refs"] == [] and loan["verification_note"]


@pytest.mark.db
async def test_analyzer_receives_candidates_context_and_language(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    analysis = FakeAnalysisModel("recording")
    ctx = with_providers(job_ctx, analysis=analysis)
    r = await api.patch("/api/v1/me/preferences", json={"explanation_language": "ja"})
    assert r.status_code == 200, r.text
    sid = await _session(api)
    await _say(api, sid, "こんにちは。")
    await drain(ctx, "voice")
    await _say(api, sid, "新しいアプリを使っています。")
    await drain(ctx, "voice")
    await drain(ctx, "analysis")
    last = analysis.inputs[-1]
    assert [c.surface for c in last.lexical_candidates] == ["アプリ"]
    assert last.lexical_candidates[0].entries[0].entry_id == "fixture:apuri"
    assert last.dictionary_version == FIXTURE_DICT and last.explanation_language == "ja"
    assert [t.speaker for t in last.nearby_turns] == ["learner", "assistant"]
    assert last.nearby_turns[0].text == "こんにちは。"


@pytest.mark.db
async def test_analyzer_failure_never_blocks_the_conversation(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """FR-113 failure injection: the reply arrives; the analysis says failed, nothing else."""
    ctx = with_providers(job_ctx, analysis=FakeAnalysisModel("down", fail_with=ProviderErrorCode.TIMEOUT))
    sid = await _session(api)
    tid = await _say(api, sid, TEXT)
    await drain(ctx, "voice")
    turns = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert [t["status"] for t in turns] == ["completed", "completed"] and turns[1]["text"]
    await drain(ctx, "analysis")
    body = await _analysis(api, tid)
    assert (body["state"], body["error_code"], body["items"]) == ("failed", "timeout", [])


@pytest.mark.db
async def test_analysis_endpoint_states_and_errors(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    tid = await _say(api, sid, TEXT)
    await drain(job_ctx, "voice")
    reply = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"][1]
    body = await _analysis(api, reply["id"])
    assert (body["state"], body["items"]) == ("not_applicable", [])
    assert (await _analysis(api, tid))["state"] == "pending"
    r = await api.get(f"/api/v1/turns/{uuid.uuid4()}/analysis")
    assert r.status_code == 404


@pytest.mark.db
async def test_failed_feedback_can_be_tried_again(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """After the analyzer failed for good, the learner can ask again: once, from the right
    origin, and only while the current revision's analysis is the one that failed."""
    down = with_providers(job_ctx, analysis=FakeAnalysisModel("down", fail_with=ProviderErrorCode.TIMEOUT))
    sid = await _session(api)
    tid = await _say(api, sid, TEXT)
    await drain(down, "voice")
    url = f"/api/v1/turns/{tid}/analysis/retry"
    assert (await api.post(url)).status_code == 409  # still pending, nothing to retry
    await drain(down, "analysis")
    assert (await _analysis(api, tid))["state"] == "failed"
    assert (await api.post(url, headers={"Origin": "https://evil.example"})).status_code == 403
    r = await api.post(url)
    assert r.status_code == 200 and r.json()["state"] == "pending"
    assert (await api.post(url)).status_code == 409  # queued once, not twice
    await drain(job_ctx, "analysis")
    assert (await _analysis(api, tid))["state"] == "completed"
