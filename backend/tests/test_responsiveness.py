"""Responsiveness: did the learner's reply answer what the partner just asked (ADR 008).

Verification is deterministic and tested directly; the pipeline with the fake analyzer. Whether a
real model judges answers well is an evaluation question (scripts/eval_analysis.py), not tested
here.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.analysis.verify import verify_output
from app.prompts import analysis as prompt
from app.providers.fake import FakeAnalysisModel
from app.providers.types import (
    CategoryAssessment,
    ConversationTurn,
    FeedbackItem,
    ReplyAnalysisInput,
    ReplyAnalysisOutput,
)
from tests.conftest import drain
from tests.test_analysis import _analysis, _say, _session, with_providers

REPLY = "お水もください。"
PARTNER = "かしこまりました。サイズはどうなさいますか。"


def _output(*items: FeedbackItem, status: str = "issues_found") -> ReplyAnalysisOutput:
    ok = CategoryAssessment(status="ok", rationale="r")
    return ReplyAnalysisOutput(
        grammar=ok,
        naturalness=ok,
        register_=ok,
        loanword_usage=ok,
        responsiveness=CategoryAssessment(status=status, rationale="r", items=items),  # type: ignore[arg-type]
        provider="test",
        model_id="m",
        prompt_version="p",
        schema_version="s",
    )


def _item(**kw: Any) -> FeedbackItem:
    base: dict[str, Any] = {
        "id": "x",
        "category": "responsiveness",
        "disposition": "correction",
        "verification_state": "accepted",
        "original_text": REPLY,
        "suggestion": "普通サイズでお願いします。それと、お水もください。",
        "explanation": "The partner asked about the size.",
        "partner_question": "サイズはどうなさいますか。",
    }
    return FeedbackItem(**{**base, **kw})


def test_an_unanswered_question_from_the_partners_turn_stays_a_correction() -> None:
    out = verify_output(_output(_item()), REPLY, (), None, PARTNER)
    [item] = out.responsiveness.items
    assert (item.verification_state, item.disposition) == ("accepted", "correction")
    assert (item.start_cp, item.end_cp) == (0, len(REPLY))
    assert out.responsiveness.status == "issues_found"


def test_a_question_the_partner_never_asked_is_withheld() -> None:
    out = verify_output(_output(_item(partner_question="辛さはどうしますか？")), REPLY, (), None, PARTNER)
    [item] = out.responsiveness.items
    assert item.verification_state == "abstained"
    assert "not in what the partner said" in (item.verification_note or "")
    assert out.responsiveness.status == "uncertain"  # nothing actionable left
    missing = verify_output(_output(_item(partner_question=None)), REPLY, (), None, PARTNER)
    assert missing.responsiveness.items[0].verification_state == "abstained"


def test_whitespace_differences_in_the_quoted_question_are_tolerated() -> None:
    out = verify_output(
        _output(_item(partner_question="サイズは どうなさいますか。")), REPLY, (), None, PARTNER
    )
    assert out.responsiveness.items[0].verification_state == "accepted"


def test_without_a_partner_turn_responsiveness_is_not_assessed() -> None:
    out = verify_output(_output(_item()), REPLY, (), None, None)
    assert out.responsiveness.status == "not_assessed"
    assert all(i.verification_state == "abstained" for i in out.responsiveness.items)


def test_partner_question_is_dropped_from_other_categories() -> None:
    grammar = _item(category="grammar", partner_question="サイズはどうなさいますか。", original_text="お水")
    ok = CategoryAssessment(status="ok", rationale="r")
    output = _output().model_copy(
        update={"grammar": CategoryAssessment(status="issues_found", rationale="r", items=(grammar,))}
    )
    out = verify_output(output, REPLY, (), None, PARTNER)
    assert out.grammar.items[0].partner_question is None
    assert ok.status == "ok"


def _ctx(*before: ConversationTurn) -> ReplyAnalysisInput:
    return ReplyAnalysisInput(
        turn_id="t",
        revision_no=1,
        text=REPLY,
        scenario="restaurant",
        target_register="polite",
        nearby_turns=before,
    )


def test_prompt_data_names_the_turn_being_answered_as_heard() -> None:
    heard = ConversationTurn(speaker="assistant", text="かしこまりました。", interrupted=True)
    data = prompt._data(_ctx(ConversationTurn(speaker="learner", text="ラーメンください。"), heard))
    assert data["partner_just_said"] == "かしこまりました。"
    assert data["conversation_before"][-1]["interrupted_by_learner"] is True
    assert prompt._data(_ctx())["partner_just_said"] is None
    assert prompt._data(_ctx(ConversationTurn(speaker="learner", text="あ")))["partner_just_said"] is None
    assert "responsiveness" in prompt.json_schema()["required"]


@pytest.mark.db
async def test_an_ignored_question_is_shown_with_the_question_and_reaches_the_summary(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    analyzer = FakeAnalysisModel("fake-analysis")
    ctx = with_providers(job_ctx, analysis=analyzer)
    sid = await _session(api, "restaurant")
    first = await _say(api, sid, "ラーメンを一つください。")  # partner: ご注文はお決まりですか。
    await drain(ctx, "voice")
    await _say(api, sid, "餃子もお願いします。")  # partner: …サイズはどうなさいますか。
    await drain(ctx, "voice")
    second = await _say(api, sid, REPLY)  # does not answer the size question
    await drain(ctx, "voice")
    await drain(ctx, "analysis")

    opening = await _analysis(api, first)
    assert opening["assessments"]["responsiveness"]["status"] in ("ok", "not_assessed")
    analysis = await _analysis(api, second)
    [item] = [i for i in analysis["items"] if i["category"] == "responsiveness"]
    assert item["disposition"] == "correction"
    assert item["partner_question"] == "サイズはどうなさいますか。"
    assert analysis["assessments"]["responsiveness"]["status"] == "issues_found"

    assert (await api.post(f"/api/v1/sessions/{sid}/end")).status_code == 200
    await drain(ctx, "analysis")
    findings = analyzer.session_inputs[-1].accepted_findings
    assert [(f.category, f.partner_question) for f in findings] == [
        ("responsiveness", "サイズはどうなさいますか。")
    ]
    summary = (await api.get(f"/api/v1/sessions/{sid}/summary")).json()
    [row] = [c for c in summary["counts"] if c["category"] == "responsiveness"]
    assert len(row["corrections"]) == 1
    assert "responsiveness" in summary["practice"]
