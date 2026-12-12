"""Grammar lists, grammar suggestions and drills (ADR 033). Fake providers: these prove checking,
storing, judging order and scoping, not the quality of exercises or verdicts."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from app.db.models import StudyDrill, StudyItem, StudyList, User
from app.domain import grammar_catalog
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.types import DrillInput, DrillOutput, JudgeInput, JudgeOutput
from app.services.drills import check_drill, normalize
from tests.conftest import drain
from tests.test_analysis import _say, _session

EVIL = {"Origin": "https://evil.example"}


def _out(prompt: str, *answers: str) -> DrillOutput:
    return DrillOutput(
        prompt=prompt,
        answers=answers,
        translation="t",
        hint="h",
        provider="fake",
        model_id="m",
        prompt_version="p",
    )


def test_every_catalogue_point_has_an_explanation_and_an_example() -> None:
    assert len({g.id for g in grammar_catalog.CATALOG}) == len(grammar_catalog.CATALOG) >= 30
    for g in grammar_catalog.CATALOG:
        assert g.label and g.label_ja and g.explanation and g.example and g.example_en, g.id
        if g.pattern is not None:  # the detector finds the point in its own example
            assert check_drill("use_pattern", g, _out("x", g.example)) == ("x", [g.example]), g.id


def test_exercises_are_checked_before_they_are_shown() -> None:
    te_iru = grammar_catalog.BY_ID["te-iru"]
    assert check_drill("fill_blank", te_iru, _out("今、本を＿＿います。", "読んで")) == (
        "今、本を＿＿います。",
        ["読んで"],
    )
    # Other ways of writing the blank are accepted; a second blank or none is not.
    written = ("今、本を＿＿います。", ["読んで"])
    assert check_drill("fill_blank", te_iru, _out("今、本を___います。", "読んで")) == written
    assert "exactly once" in str(check_drill("fill_blank", te_iru, _out("＿＿本を＿＿います。", "読んで")))
    assert "exactly once" in str(check_drill("fill_blank", te_iru, _out("本を読んでいます。", "読んで")))
    # A model answer that does not use the point is dropped, and with none left the exercise is refused.
    assert check_drill(
        "use_pattern", te_iru, _out("Say you are reading.", "本を読みます。", "本を読んでいます。")
    ) == (
        "Say you are reading.",
        ["本を読んでいます。"],
    )
    assert "does not use" in str(check_drill("use_pattern", te_iru, _out("Say it.", "本を読みます。")))
    # Points the detector does not know are not checked that way.
    giving = grammar_catalog.BY_ID["giving-receiving"]
    said = "友達が本をくれました。"
    assert check_drill("use_pattern", giving, _out("Say it.", said)) == ("Say it.", [said])


def test_answers_compare_without_width_spaces_or_final_punctuation() -> None:
    assert normalize(" 読んで ") == normalize("読んで") == "読んで"
    assert (
        normalize("本を読んでいます。") == normalize("本を読んでいます") == normalize("本を 読んでいます！")
    )
    assert normalize("ＡＢＣ") == "ABC"


async def _grammar_list(api: httpx.AsyncClient) -> str:
    lists = (await api.get("/api/v1/study/lists")).json()["items"]
    return str(next(x["id"] for x in lists if x["kind"] == "grammar"))


async def _save(api: httpx.AsyncClient, point: str, **extra: Any) -> dict[str, Any]:
    r = await api.post(
        "/api/v1/study/items",
        json={"list_id": await _grammar_list(api), "entry_id": point, "sense_index": 1, **extra},
    )
    assert r.status_code == 201, r.text
    return dict(r.json())


pytestmark = pytest.mark.db


def _analysis(api: httpx.AsyncClient) -> Any:
    """The analysis model the API uses (drills are made and judged in the request)."""
    return api._transport.app.state.providers.analysis  # type: ignore[attr-defined]


async def test_the_catalogue_is_served(api: httpx.AsyncClient) -> None:
    r = (await api.get("/api/v1/study/grammar-points")).json()
    assert r["catalog_version"] == grammar_catalog.CATALOG_VERSION
    by_id = {p["id"]: p for p in r["items"]}
    assert by_id["te-iru"]["checkable"] and not by_id["wa-vs-ga"]["checkable"]
    assert by_id["te-iru"]["example"] == "今、本を読んでいます。"


async def test_grammar_points_are_saved_from_the_catalogue_only(api: httpx.AsyncClient) -> None:
    item = await _save(api, "te-iru")
    assert (item["kind"], item["expression"], item["reading"]) == ("grammar", "～ている", "")
    assert item["meaning"].startswith("Ongoing action or state: ")
    assert item["ruby"] == [{"text": "～ている", "reading": None}]
    grammar = await _grammar_list(api)
    r = await api.post(
        "/api/v1/study/items", json={"list_id": grammar, "entry_id": "made-up", "sense_index": 1}
    )
    assert r.status_code == 404 and r.json()["error"]["code"] == "unknown_entry"
    r = await api.post(
        "/api/v1/study/items", json={"list_id": grammar, "entry_id": "te-iru", "sense_index": 2}
    )
    assert r.status_code == 404
    r = await api.post(
        "/api/v1/study/items", json={"list_id": grammar, "entry_id": "fixture:taberu", "sense_index": 1}
    )
    assert r.status_code == 404  # a dictionary word is not a grammar point
    # Words and grammar are reviewed apart.
    assert [
        c["item"]["kind"]
        for c in (await api.get("/api/v1/study/review", params={"kind": "grammar"})).json()["items"]
    ] == ["grammar"]
    assert (await api.get("/api/v1/study/review")).json()["items"] == []


async def test_grammar_to_practise_is_suggested_after_a_session(api: httpx.AsyncClient, job_ctx: Any) -> None:
    sid = await _session(api)
    await _say(api, sid, "マンションに住んでいます。")
    await drain(job_ctx, "voice")
    assert (await api.post(f"/api/v1/sessions/{sid}/end")).status_code == 200
    await drain(job_ctx, "analysis")
    found = (await api.get(f"/api/v1/sessions/{sid}/study-suggestions")).json()
    grammar = [i for i in found["items"] if i["kind"] == "grammar"]
    assert [i["entry_id"] for i in grammar] == ["te-iru"]
    assert grammar[0]["meaning"].startswith("Ongoing action or state: ")  # the catalogue's, not the model's
    assert grammar[0]["source_sentence"] == "マンションに住んでいます。"
    await _save(api, "te-iru", source_turn_id=grammar[0]["source_turn_id"])
    again = (await api.get(f"/api/v1/sessions/{sid}/study-suggestions")).json()
    assert next(i for i in again["items"] if i["kind"] == "grammar")["saved_in"] == [await _grammar_list(api)]


async def test_points_outside_the_catalogue_are_dropped(
    api: httpx.AsyncClient, job_ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.providers.types import GrammarSuggestionOutput, SuggestedPoint

    async def proposes(context: Any) -> GrammarSuggestionOutput:
        points = (
            SuggestedPoint(id="ni-vs-de-place", reason="r", turn="R1"),
            SuggestedPoint(id="invented", reason="r", turn="R1"),
            SuggestedPoint(id="ni-vs-de-place", reason="twice", turn="R1"),
        )
        return GrammarSuggestionOutput(points=points, provider="fake", model_id="m", prompt_version="p")

    monkeypatch.setattr(job_ctx.providers.analysis, "suggest_grammar", proposes)
    sid = await _session(api)
    await _say(api, sid, "東京で住んでいます。")
    await drain(job_ctx, "voice")
    await api.post(f"/api/v1/sessions/{sid}/end")
    await drain(job_ctx, "analysis")
    found = (await api.get(f"/api/v1/sessions/{sid}/study-suggestions")).json()
    assert [i["entry_id"] for i in found["items"] if i["kind"] == "grammar"] == ["ni-vs-de-place"]
    assert found["dropped"] >= 2


async def test_a_drill_is_answered_once_and_can_be_overruled(api: httpx.AsyncClient, job_ctx: Any) -> None:
    item = await _save(api, "te-iru")
    url = f"/api/v1/study/items/{item['id']}/drills"
    assert (await api.post(url, headers=EVIL)).status_code == 403
    r = await api.post(url)
    assert r.status_code == 201, r.text
    drill = r.json()
    assert drill["kind"] == "fill_blank" and drill["prompt"].count("＿＿") == 1 and drill["is_fixture"]
    assert drill["answers"] is None and drill["verdict"] is None  # no answers before answering
    did = drill["id"]
    assert (
        await api.put(f"/api/v1/study/drills/{did}/overrule", json={"verdict": "correct"})
    ).status_code == 409

    analysis = _analysis(api)
    judged = len(analysis.judge_inputs)
    first = (await api.post(f"/api/v1/study/drills/{did}/answer", json={"answer": "今"})).json()
    assert (first["verdict"], first["verdict_source"]) == ("correct", "exact")
    assert first["answers"] == ["今、本を読んでいます。"] and len(analysis.judge_inputs) == judged
    assert (await api.post(f"/api/v1/study/drills/{did}/answer", json={"answer": "今 "})).json() == first
    r = await api.post(f"/api/v1/study/drills/{did}/answer", json={"answer": "昨日"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_answered"

    # The next exercise asks for a sentence, and an answer that is not a model answer is judged.
    second = (await api.post(url)).json()
    assert second["kind"] == "use_pattern" and second["translation"] is None
    assert analysis.drill_inputs[-1].avoid == (drill["prompt"],)
    judged_answer = (
        await api.post(f"/api/v1/study/drills/{second['id']}/answer", json={"answer": "正しく読んでいます"})
    ).json()
    assert (judged_answer["verdict"], judged_answer["verdict_source"]) == ("correct", "model")
    assert judged_answer["feedback"] == "Fixture verdict."
    assert analysis.judge_inputs[-1].learner_answer == "正しく読んでいます"
    third = (await api.post(url)).json()
    wrong = (
        await api.post(f"/api/v1/study/drills/{third['id']}/answer", json={"answer": "わかりません"})
    ).json()
    assert wrong["verdict"] == "incorrect"
    assert analysis.judge_inputs[-1].learner_answer.count("わかりません") == 1  # filled into the blank
    over = (await api.put(f"/api/v1/study/drills/{third['id']}/overrule", json={"verdict": "correct"})).json()
    assert (over["verdict"], over["learner_verdict"]) == ("incorrect", "correct")
    back = (await api.put(f"/api/v1/study/drills/{third['id']}/overrule", json={"verdict": None})).json()
    assert back["learner_verdict"] is None


async def test_a_right_verdict_without_the_point_counts_as_wrong(
    api: httpx.AsyncClient, job_ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fine_but_not_the_point(context: JudgeInput) -> JudgeOutput:
        return JudgeOutput(
            verdict="correct",
            uses_point=False,
            explanation="Fine, but no ～ている.",
            corrected="",
            provider="fake",
            model_id="m",
            prompt_version="p",
        )

    item = await _save(api, "te-iru")
    drill = (await api.post(f"/api/v1/study/items/{item['id']}/drills")).json()
    monkeypatch.setattr(_analysis(api), "judge_drill", fine_but_not_the_point)
    result = (
        await api.post(f"/api/v1/study/drills/{drill['id']}/answer", json={"answer": "読みます"})
    ).json()
    assert result["verdict"] == "incorrect" and result["corrected"] is None


async def test_a_refused_exercise_is_written_again_once(
    api: httpx.AsyncClient, job_ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[DrillInput] = []

    async def writes(context: DrillInput) -> DrillOutput:
        asked.append(context)
        if len(asked) == 1:
            return _out("今、本を読んでいます。", "読んで")  # no blank
        return _out("今、本を＿＿います。", "読んで")

    monkeypatch.setattr(_analysis(api), "write_drill", writes)
    item = await _save(api, "te-iru")
    r = await api.post(f"/api/v1/study/items/{item['id']}/drills")
    assert r.status_code == 201 and len(asked) == 2
    assert asked[0].problem is None and "exactly once" in (asked[1].problem or "")

    async def never(context: DrillInput) -> DrillOutput:
        return _out("本を読みます。", "読み")

    monkeypatch.setattr(_analysis(api), "write_drill", never)
    r = await api.post(f"/api/v1/study/items/{item['id']}/drills")
    assert r.status_code == 503 and r.json()["error"]["code"] == "drill_unavailable"

    async def down(context: Any) -> Any:
        raise ProviderError(ProviderErrorCode.TIMEOUT, role="analysis", provider="fake", message="slow")

    monkeypatch.setattr(_analysis(api), "write_drill", down)
    assert (await api.post(f"/api/v1/study/items/{item['id']}/drills")).status_code == 503


async def test_a_judge_failure_leaves_the_drill_unanswered(
    api: httpx.AsyncClient, job_ctx: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await _save(api, "te-iru")
    drill = (await api.post(f"/api/v1/study/items/{item['id']}/drills")).json()

    async def down(context: Any) -> Any:
        raise ProviderError(ProviderErrorCode.TIMEOUT, role="analysis", provider="fake", message="slow")

    monkeypatch.setattr(_analysis(api), "judge_drill", down)
    url = f"/api/v1/study/drills/{drill['id']}/answer"
    assert (await api.post(url, json={"answer": "違う"})).status_code == 503
    monkeypatch.undo()
    assert (await api.post(url, json={"answer": "違う"})).json()["verdict"] == "incorrect"


async def test_words_have_no_drills_and_others_drills_are_out_of_reach(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    lists = (await api.get("/api/v1/study/lists")).json()["items"]
    words = next(x["id"] for x in lists if x["kind"] == "vocabulary")
    word = (
        await api.post(
            "/api/v1/study/items", json={"list_id": words, "entry_id": "fixture:taberu", "sense_index": 1}
        )
    ).json()
    r = await api.post(f"/api/v1/study/items/{word['id']}/drills")
    assert r.status_code == 409 and r.json()["error"]["code"] == "not_grammar"

    async with job_ctx.sessionmaker() as db:
        other = User(is_demo=False, oidc_issuer="https://issuer.test", oidc_subject="drill-owner")
        db.add(other)
        await db.flush()
        theirs = StudyList(owner_user_id=other.id, kind="grammar", name="Theirs")
        db.add(theirs)
        await db.flush()
        point = StudyItem(
            owner_user_id=other.id,
            list_id=theirs.id,
            kind="grammar",
            entry_id="te-iru",
            sense_index=1,
            expression="～ている",
            reading="",
            meaning="m",
            dictionary_version="v",
            card={},
            due_at=theirs.created_at,
        )
        db.add(point)
        await db.flush()
        drill = StudyDrill(
            owner_user_id=other.id,
            item_id=point.id,
            kind="fill_blank",
            point_id="te-iru",
            prompt="＿＿",
            translation="t",
            hint="h",
            answers=["a"],
            checked_by_detector=True,
            provider="fake",
            model_id="m",
            prompt_version="p",
        )
        db.add(drill)
        await db.commit()
        item_id, drill_id = point.id, drill.id
    assert (await api.post(f"/api/v1/study/items/{item_id}/drills")).status_code == 404
    assert (await api.get(f"/api/v1/study/drills/{drill_id}")).status_code == 404
    assert (
        await api.post(f"/api/v1/study/drills/{drill_id}/answer", json={"answer": "a"})
    ).status_code == 404
    r = await api.put(f"/api/v1/study/drills/{drill_id}/overrule", json={"verdict": "correct"})
    assert r.status_code == 404


async def test_model_answers_the_judge_rejects_are_not_shown(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    analysis = _analysis(api)

    async def writes(context: DrillInput) -> DrillOutput:
        return _out("先生に本を＿＿。", "くれました", "いただきました")

    async def judges(context: JudgeInput) -> JudgeOutput:
        right = "いただきました" in context.learner_answer
        return JudgeOutput(
            verdict="correct" if right else "incorrect",
            uses_point=True,
            explanation="e",
            corrected="",
            provider="fake",
            model_id="m",
            prompt_version="p",
        )

    monkeypatch.setattr(analysis, "write_drill", writes)
    monkeypatch.setattr(analysis, "judge_drill", judges)
    item = await _save(api, "giving-receiving")  # the detector cannot check this point
    drill = (await api.post(f"/api/v1/study/items/{item['id']}/drills")).json()
    answered = (
        await api.post(f"/api/v1/study/drills/{drill['id']}/answer", json={"answer": "いただきました"})
    ).json()
    assert answered["verdict_source"] == "exact" and answered["answers"] == ["先生に本をいただきました。"]

    async def never_right(context: JudgeInput) -> JudgeOutput:
        return (await judges(context)).model_copy(update={"verdict": "incorrect"})

    monkeypatch.setattr(analysis, "judge_drill", never_right)
    r = await api.post(f"/api/v1/study/items/{item['id']}/drills")
    assert r.status_code == 503 and r.json()["error"]["code"] == "drill_unavailable"


async def test_an_answer_about_something_else_counts_as_wrong(
    api: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = await _save(api, "te-iru")
    await api.post(f"/api/v1/study/items/{item['id']}/drills")  # fill_blank
    drill = (await api.post(f"/api/v1/study/items/{item['id']}/drills")).json()  # use_pattern

    async def off_task(context: JudgeInput) -> JudgeOutput:
        return JudgeOutput(
            verdict="correct",
            uses_point=True,
            fits_task=False,
            explanation="Right grammar, but not what was asked.",
            corrected="",
            provider="fake",
            model_id="m",
            prompt_version="p",
        )

    monkeypatch.setattr(_analysis(api), "judge_drill", off_task)
    r = await api.post(f"/api/v1/study/drills/{drill['id']}/answer", json={"answer": "ご飯を食べています"})
    assert r.json()["verdict"] == "incorrect"


def test_the_detector_sees_through_passive_and_causative_endings() -> None:
    from app.analysis.grammar_patterns import find_patterns
    from app.text.tokens import morphemes

    def found(text: str) -> list[tuple[str, str]]:
        return [(m.pattern.id, m.surface) for m in find_patterns(morphemes(text))]

    assert found("部長から説明されました。") == [("masu-past", "されました")]
    assert found("食べさせられました。") == [("masu-past", "食べさせられました")]
    assert ("nakereba-naranai", "させなければなり") in found("完成させなければなりません。")
    assert found("本が読まれています。") == [("te-iru", "読まれてい")]
    assert found("本を読みました。") == [("masu-past", "読みました")]
