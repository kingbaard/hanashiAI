"""Grammar drills for saved grammar points (ADR 033; FR-063).

The analysis model writes each exercise; the server checks it before showing it: a
fill-in-the-blank sentence has exactly one blank, and where the rule-based detector knows the
point, a model answer must use it. An answer that matches a model answer (after normalising width,
spaces and final punctuation) is right at once; any other answer is judged by the analysis model,
which is told to accept valid alternatives. The learner may overrule the verdict. Owner-scoped;
nothing is held open while the model writes.
"""

from __future__ import annotations

import logging
import re
import unicodedata
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.grammar_patterns import find_patterns
from app.db.models import Profile, StudyDrill, StudyItem, User
from app.domain import grammar_catalog
from app.domain.grammar_catalog import GrammarPoint
from app.prompts.drills import BLANK
from app.providers.errors import ProviderError
from app.providers.protocols import AnalysisModel
from app.providers.types import DrillInput, DrillKind, DrillOutput, JudgeInput, JudgeOutput
from app.schemas.study import DrillOut, GrammarPointOut, GrammarPoints
from app.services.errors import DomainError, NotFound
from app.text.tokens import morphemes

log = logging.getLogger(__name__)

_AVOID = 5  # recent exercises the model is asked not to repeat
_BLANKS = re.compile(r"[＿_]{2,}|＿|（\s*）|\(\s*\)")
_FINAL = "。.!?、,…~〜"


class NotGrammar(DomainError):
    code = "not_grammar"
    status_code = 409


class DrillUnavailable(DomainError):
    code = "drill_unavailable"
    status_code = 503


class AlreadyAnswered(DomainError):
    code = "already_answered"
    status_code = 409


class NotAnswered(DomainError):
    code = "not_answered"
    status_code = 409


def point_out(point: GrammarPoint) -> GrammarPointOut:
    return GrammarPointOut(
        id=point.id,
        label=point.label,
        label_ja=point.label_ja,
        explanation=point.explanation,
        example=point.example,
        example_en=point.example_en,
        checkable=point.pattern is not None,
    )


def catalog() -> GrammarPoints:
    return GrammarPoints(
        catalog_version=grammar_catalog.CATALOG_VERSION,
        items=[point_out(p) for p in grammar_catalog.CATALOG],
    )


def normalize(text: str) -> str:
    """For comparing answers: NFKC width, no spaces, no final punctuation."""
    flat = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    return flat.rstrip(_FINAL).lstrip("「").rstrip("」")


def _uses(point: GrammarPoint, sentence: str) -> bool:
    pattern = point.pattern
    return pattern is not None and any(m.pattern.id == pattern.id for m in find_patterns(morphemes(sentence)))


def check_drill(kind: DrillKind, point: GrammarPoint, out: DrillOutput) -> tuple[str, list[str]] | str:
    """The exercise's prompt and the model answers that pass, or why it is refused."""
    answers = [a.strip() for a in out.answers if a.strip() and "＿" not in a and "_" not in a]
    if kind == "fill_blank":
        prompt = _BLANKS.sub(BLANK, out.prompt.strip())
        if prompt.count(BLANK) != 1:
            return f"the sentence must contain {BLANK} exactly once."
        answers = [a for a in answers if a not in prompt]
        sentences = {a: prompt.replace(BLANK, a) for a in answers}
    else:
        prompt = out.prompt.strip()
        sentences = {a: a for a in answers}
    if not answers:
        return "no usable model answer."
    if point.pattern is not None:
        answers = [a for a in answers if _uses(point, sentences[a])]
        if not answers:
            whole = next(iter(sentences.values()))
            if kind == "fill_blank":
                return (
                    f"with your answer in the blank the sentence reads 「{whole}」, which does not use "
                    f"{point.label_ja}; the answer must be the whole part that shows it."
                )
            return f"the answer 「{whole}」 does not use {point.label_ja}."
    return prompt, answers


def _full(drill: StudyDrill, answer: str) -> str:
    return drill.prompt.replace(BLANK, answer) if drill.kind == "fill_blank" else answer


def _point(drill: StudyDrill) -> GrammarPoint:
    point = grammar_catalog.get(drill.point_id)
    if point is None:  # a catalogue point was removed; its drills cannot be shown
        raise NotFound("this grammar point is no longer in the catalogue")
    return point


def drill_out(drill: StudyDrill) -> DrillOut:
    point = _point(drill)
    answered = drill.learner_answer is not None
    return DrillOut(
        id=drill.id,
        item_id=drill.item_id,
        kind=drill.kind,
        point=point_out(point),
        prompt=drill.prompt,
        translation=drill.translation if drill.kind == "fill_blank" else None,
        hint=drill.hint,
        model_id=drill.model_id,
        is_fixture=drill.provider == "fake",
        learner_answer=drill.learner_answer,
        verdict=drill.verdict,
        verdict_source=drill.verdict_source,
        feedback=drill.feedback,
        corrected=drill.corrected,
        answers=[_full(drill, a) for a in drill.answers] if answered else None,
        learner_verdict=drill.learner_verdict,
    )


def _call(verdict: JudgeOutput) -> str:
    """Not using the point, or not doing what was asked, is not a right answer to the exercise,
    whatever else is fine about it."""
    if verdict.verdict == "correct" and not (verdict.uses_point and verdict.fits_task):
        return "incorrect"
    return verdict.verdict


async def _vet(
    model: AnalysisModel,
    kind: DrillKind,
    point: GrammarPoint,
    checked: tuple[str, list[str]],
    translation: str,
    language: str,
) -> tuple[str, list[str]] | str:
    """Keeps the model answers the judge also calls right (a second, independent prompt; it can
    still be wrong). The detector cannot see a wrong particle or verb, so this is the check for
    the rest of the sentence."""
    prompt, answers = checked
    kept = []
    for answer in answers:
        full = prompt.replace(BLANK, answer) if kind == "fill_blank" else answer
        verdict = await model.judge_drill(
            JudgeInput(
                kind=kind,
                label=point.label,
                label_ja=point.label_ja,
                explanation=point.explanation,
                prompt=prompt,
                translation=translation,
                answers=(),
                learner_answer=full,
                explanation_language="ja" if language == "ja" else "en",
            )
        )
        if _call(verdict) == "correct":
            kept.append(answer)
    if not kept:
        return "on checking, none of the model answers was right."
    return prompt, kept


async def _profile(db: AsyncSession, owner: User) -> tuple[str, str]:
    profile = await db.get(Profile, owner.id)
    level = profile.skill_level if profile else "beginner"
    language = "ja" if profile and profile.explanation_language == "ja" else "en"
    return level, language


async def new_drill(db: AsyncSession, owner: User, model: AnalysisModel, item_id: uuid.UUID) -> DrillOut:
    """Writes, checks and stores one exercise for a saved grammar point. Exercises alternate
    between filling a blank and saying something with the point. Asks the model once more if
    the first exercise is refused; 503 ``drill_unavailable`` if neither passes."""
    item = await db.scalar(
        select(StudyItem).where(StudyItem.id == item_id, StudyItem.owner_user_id == owner.id)
    )
    if item is None:
        raise NotFound("item not found")
    point = grammar_catalog.get(item.entry_id) if item.kind == "grammar" else None
    if point is None:
        raise NotGrammar("drills are for grammar points")
    done = (
        await db.scalar(select(func.count()).select_from(StudyDrill).where(StudyDrill.item_id == item.id))
        or 0
    )
    kind: DrillKind = "fill_blank" if done % 2 == 0 else "use_pattern"
    recent = (
        await db.scalars(
            select(StudyDrill.prompt)
            .where(StudyDrill.item_id == item.id)
            .order_by(StudyDrill.created_at.desc())
            .limit(_AVOID)
        )
    ).all()
    level, language = await _profile(db, owner)
    context = DrillInput(
        kind=kind,
        point_id=point.id,
        label=point.label,
        label_ja=point.label_ja,
        explanation=point.explanation,
        example=point.example,
        skill_level=level,
        explanation_language=language,
        source_sentence=item.source_sentence,
        avoid=tuple(recent),
    )
    owner_id, source = owner.id, item.id
    await db.commit()  # nothing held while the model writes
    checked: tuple[str, list[str]] | str = "not written"
    out: DrillOutput | None = None
    for _ in range(2):
        try:
            out = await model.write_drill(context)
        except ProviderError as exc:
            raise DrillUnavailable("no exercise could be written; try again") from exc
        checked = check_drill(kind, point, out)
        if not isinstance(checked, str):
            try:
                checked = await _vet(model, kind, point, checked, out.translation, language)
            except ProviderError as exc:
                raise DrillUnavailable("no exercise could be written; try again") from exc
        if not isinstance(checked, str):
            break
        log.info("drill refused", extra={"point_id": point.id, "kind": kind, "problem": checked})
        context = context.model_copy(update={"problem": checked})
    if isinstance(checked, str) or out is None:
        raise DrillUnavailable("no usable exercise could be written; try again")
    prompt, answers = checked
    drill = StudyDrill(
        owner_user_id=owner_id,
        item_id=source,
        kind=kind,
        point_id=point.id,
        prompt=prompt,
        translation=out.translation,
        hint=out.hint,
        answers=answers,
        checked_by_detector=point.pattern is not None,
        provider=out.provider,
        model_id=out.model_id,
        prompt_version=out.prompt_version,
    )
    db.add(drill)
    await db.commit()
    return drill_out(drill)


async def _drill(
    db: AsyncSession, owner: User, drill_id: uuid.UUID, *, for_update: bool = False
) -> StudyDrill:
    stmt = select(StudyDrill).where(StudyDrill.id == drill_id, StudyDrill.owner_user_id == owner.id)
    drill = await db.scalar(stmt.with_for_update() if for_update else stmt)
    if drill is None:
        raise NotFound("drill not found")
    return drill


def _same(drill: StudyDrill, answer: str) -> DrillOut:
    if normalize(drill.learner_answer or "") != normalize(answer):
        raise AlreadyAnswered("this exercise has been answered; start another")
    return drill_out(drill)


async def answer_drill(
    db: AsyncSession, owner: User, model: AnalysisModel, drill_id: uuid.UUID, answer: str
) -> DrillOut:
    """Checks the learner's answer once. Sending the same answer again returns the same result;
    a different one is refused (409 ``already_answered``)."""
    drill = await _drill(db, owner, drill_id)
    if drill.learner_answer is not None:
        return _same(drill, answer)
    given = normalize(answer)
    exact = next(
        (a for a in drill.answers if given in {normalize(a), normalize(_full(drill, a))}),
        None,
    )
    if exact is not None:
        drill = await _drill(db, owner, drill_id, for_update=True)
        if drill.learner_answer is not None:
            await db.commit()
            return _same(drill, answer)
        drill.learner_answer, drill.verdict, drill.verdict_source = answer.strip(), "correct", "exact"
        drill.corrected, drill.answered_at = _full(drill, exact), datetime.now(UTC)
        await db.commit()
        return drill_out(drill)

    point = _point(drill)
    _, language = await _profile(db, owner)
    context = JudgeInput(
        kind=drill.kind,
        label=point.label,
        label_ja=point.label_ja,
        explanation=point.explanation,
        prompt=drill.prompt,
        translation=drill.translation,
        answers=tuple(_full(drill, a) for a in drill.answers),
        learner_answer=_full(drill, answer.strip()) if BLANK not in answer else answer.strip(),
        explanation_language=language,
    )
    await db.commit()
    try:
        verdict = await model.judge_drill(context)
    except ProviderError as exc:
        raise DrillUnavailable("the answer could not be checked; try again") from exc
    drill = await _drill(db, owner, drill_id, for_update=True)
    if drill.learner_answer is not None:  # answered meanwhile
        await db.commit()
        return _same(drill, answer)
    call = _call(verdict)
    drill.learner_answer, drill.verdict, drill.verdict_source = answer.strip(), call, "model"
    drill.feedback, drill.corrected = verdict.explanation, verdict.corrected or None
    drill.judge_model_id, drill.judge_prompt_version = verdict.model_id, verdict.prompt_version
    drill.answered_at = datetime.now(UTC)
    await db.commit()
    return drill_out(drill)


async def overrule(db: AsyncSession, owner: User, drill_id: uuid.UUID, verdict: str | None) -> DrillOut:
    """The learner's own call on their answer, kept beside the verdict, which is not changed."""
    drill = await _drill(db, owner, drill_id, for_update=True)
    if drill.learner_answer is None:
        await db.commit()
        raise NotAnswered("answer the exercise first")
    drill.learner_verdict = verdict
    await db.commit()
    return drill_out(drill)


async def get_drill(db: AsyncSession, owner: User, drill_id: uuid.UUID) -> DrillOut:
    return drill_out(await _drill(db, owner, drill_id))
