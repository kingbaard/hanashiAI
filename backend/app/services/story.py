"""Storytelling sessions (ADR 036): when one ends, the analysis model tells the learner's story
again naturally and gives a few tips on telling it. Off the reply path, in lane ``analysis``.

The model proposes; this checks: a tip must quote words the learner actually said (its quote is
found in one of their current lines), or it is left out. The review keeps the lines it was
written from, so an edit afterwards marks it out of date, and the learner can ask again.
"""

from __future__ import annotations

import logging
import re
import unicodedata
import uuid
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ConversationSession, StoryReview, User
from app.domain.setup import load_setup
from app.jobs.queue import enqueue
from app.prompts.story import TIP_KINDS
from app.providers.errors import ProviderError, ProviderErrorCode
from app.providers.protocols import AnalysisModel
from app.providers.types import StoryReviewInput
from app.schemas.story import StoryReviewOut, StoryTipOut
from app.services import study
from app.services.errors import DomainError
from app.services.turns import _owned_session

log = logging.getLogger(__name__)

KIND_REVIEW_STORY = "review_story"
STORYTELLING = "storytelling"
MIN_STORY_CHARS = 30  # less than this is not a story to review
_JAPANESE = re.compile("[ぁ-んァ-ヶ一-龯]")


class NotStorytelling(DomainError):
    code = "not_storytelling"
    status_code = 409


class StoryNotEnded(DomainError):
    code = "session_not_ended"
    status_code = 409


async def enqueue_review(
    db: AsyncSession, session: ConversationSession, *, max_attempts: int, again: bool = False
) -> None:
    """Asks for the review of a storytelling session that has ended. Does not commit."""
    if session.scenario != STORYTELLING:
        return
    row = await db.get(StoryReview, session.id)
    if row is None:
        db.add(StoryReview(session_id=session.id, owner_user_id=session.owner_user_id))
    elif again:
        row.state, row.polished, row.tips, row.dropped, row.ready_at = "pending", None, [], 0, None
    else:
        return
    await enqueue(
        db,
        kind=KIND_REVIEW_STORY,
        lane="analysis",
        dedupe_key=f"{KIND_REVIEW_STORY}:{session.id}:{uuid.uuid4() if again else 'end'}",
        payload={"session_id": str(session.id)},
        max_attempts=max_attempts,
        priority=-10,
    )


def _plain(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def check_tips(
    output_tips: tuple[object, ...], learner: list[tuple[uuid.UUID, str]]
) -> tuple[list[dict[str, str | None]], int]:
    """The tips whose quote is in one of the learner's lines (or that quote nothing); ``dropped``
    counts those whose quote is not. A tip that shows no better way (praise, a remark) is left out
    without counting: it is not advice."""
    kept: list[dict[str, str | None]] = []
    dropped = 0
    for tip in output_tips:
        quote = str(getattr(tip, "quote", "")).strip().strip("「」")
        kind = str(getattr(tip, "kind", "other"))
        turn_id = None
        if quote:
            turn_id = next((t for t, text in learner if _plain(quote) in _plain(text)), None)
            if turn_id is None:
                dropped += 1
                continue
        if not str(getattr(tip, "better", "")).strip():
            continue
        kept.append(
            {
                "kind": kind if kind in TIP_KINDS else "other",
                "tip": str(getattr(tip, "tip", "")),
                "quote": quote,
                "better": str(getattr(tip, "better", "")),
                "turn_id": str(turn_id) if turn_id else None,
            }
        )
    return kept, dropped


async def _lines(
    db: AsyncSession, session: ConversationSession, skill_level: str, explanation_language: str
) -> tuple[StoryReviewInput, list[tuple[uuid.UUID, str]]]:
    context, by_label = await study.suggestion_input(db, session, skill_level, explanation_language)
    learner = [by_label[line.split(" ", 1)[0]] for line in context.turns if line.startswith("R")]
    setup = load_setup(session.setup)
    review = StoryReviewInput(
        target_register=session.register,
        skill_level=skill_level,
        explanation_language=explanation_language,
        topic=setup.story if setup else None,
        turns=context.turns,
    )
    return review, learner


async def make_review(
    db: AsyncSession,
    session_id: uuid.UUID,
    model: AnalysisModel,
    *,
    skill_level: str,
    explanation_language: str,
) -> None:
    """The ``review_story`` job. A provider error is raised for the job to retry; ``mark_failed``
    records the final failure."""
    row = await db.get(StoryReview, session_id)
    session = await db.get(ConversationSession, session_id)
    if row is None or session is None or session.status == "deleting":
        return
    context, learner = await _lines(db, session, skill_level, explanation_language)
    story = "\n".join(text for _, text in learner)
    await db.commit()  # nothing held while the model writes
    if len(_plain(story)) < MIN_STORY_CHARS:
        output = None
    else:
        output = await model.review_story(context)
        if not _JAPANESE.search(output.polished):
            raise ProviderError(
                ProviderErrorCode.INVALID_RESPONSE,
                role="analysis",
                provider=output.provider,
                message="the story was not told again in Japanese",
            )
    row = await db.get(StoryReview, session_id, with_for_update=True)
    if row is None:
        return
    row.story = story
    if output is None:
        row.state = "too_short"
    else:
        tips, dropped = check_tips(output.tips, learner)
        row.state, row.polished, row.tips, row.dropped = "ready", output.polished, tips, dropped
        row.provider, row.model_id, row.prompt_version = (
            output.provider,
            output.model_id,
            output.prompt_version,
        )
    row.ready_at = datetime.now(UTC)
    await db.commit()


async def mark_failed(db: AsyncSession, session_id: uuid.UUID) -> None:
    row = await db.get(StoryReview, session_id, with_for_update=True)
    if row is not None and row.state == "pending":
        row.state = "failed"
    await db.commit()


async def review(db: AsyncSession, owner: User, session_id: uuid.UUID) -> StoryReviewOut:
    session = await _owned_session(db, owner, session_id)
    if session.scenario != STORYTELLING:
        raise NotStorytelling("only a storytelling session has a story review")
    setup = load_setup(session.setup)
    _, learner = await _lines(db, session, session.skill_level, "en")
    now = [text for _, text in learner]
    row = await db.get(StoryReview, session.id)
    if row is None:
        return StoryReviewOut(
            state="waiting",
            topic=setup.story if setup else None,
            story=now,
            polished=None,
            tips=[],
            dropped=0,
            stale=False,
            model_id=None,
            prompt_version=None,
            is_fixture=False,
        )
    return StoryReviewOut(
        state=row.state,
        topic=setup.story if setup else None,
        story=now,
        polished=row.polished,
        tips=[StoryTipOut.model_validate(t) for t in row.tips],
        dropped=row.dropped,
        stale=row.story is not None and row.story != "\n".join(now),
        model_id=row.model_id,
        prompt_version=row.prompt_version,
        is_fixture=row.provider == "fake",
    )


async def ask_again(
    db: AsyncSession, owner: User, session_id: uuid.UUID, *, max_attempts: int
) -> StoryReviewOut:
    session = await _owned_session(db, owner, session_id, for_update=True)
    if session.scenario != STORYTELLING:
        await db.commit()
        raise NotStorytelling("only a storytelling session has a story review")
    if session.status != "ended":
        await db.commit()
        raise StoryNotEnded("the story is reviewed once the session has ended")
    await enqueue_review(db, session, max_attempts=max_attempts, again=True)
    await db.commit()
    return await review(db, owner, session_id)
