"""Grammar goals for a session (ADR 035): saved grammar points the learner chose to use.

The learner picks up to ``MAX_GOALS`` points from the grammar catalogue when starting a session.
Only points the rule-based detector knows can be goals: a goal is met when the detector finds the
pattern in one of the learner's current transcripts, worked out on each read, so an edited reply
counts as it now reads. No model judges this. The partner is told the goals not yet met and makes
room for them without naming them. When the session ends, each met goal that is a saved grammar
item counts as one review rated ``good`` (``source='conversation'``), once per session.
"""

from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.analysis.grammar_patterns import find_patterns
from app.db.models import ConversationSession, StudyItem, StudyReview, TranscriptRevision
from app.db.models import Turn as TurnRow
from app.domain import grammar_catalog
from app.domain import study as schedule
from app.providers.types import GrammarGoalHint
from app.schemas.scenes import GrammarGoalOut
from app.services.errors import DomainError
from app.text.tokens import morphemes

MAX_GOALS = 2
_REVIEW_NS = uuid.UUID("5b0c3d9e-6a8f-4a51-9d0e-35a1c0ffee35")  # client_review_id per session and item


class InvalidGrammarGoal(DomainError):
    code = "invalid_grammar_goal"
    status_code = 422


def check_goals(ids: list[str]) -> list[str]:
    """The goals as stored: catalogue points the detector knows, once each, at most ``MAX_GOALS``."""
    kept: list[str] = []
    for point_id in ids:
        point = grammar_catalog.get(point_id)
        if point is None:
            raise InvalidGrammarGoal(f"the grammar catalogue has no point {point_id!r}")
        if point.pattern is None:
            raise InvalidGrammarGoal(f"{point.label} cannot be checked in conversation yet")
        if point_id not in kept:
            kept.append(point_id)
    if len(kept) > MAX_GOALS:
        raise InvalidGrammarGoal(f"choose at most {MAX_GOALS} grammar goals")
    return kept


@dataclass(frozen=True)
class _Said:
    turn_id: uuid.UUID
    text: str


async def _learner_texts(db: AsyncSession, session_id: uuid.UUID) -> list[_Said]:
    rows = await db.execute(
        select(TurnRow.id, TranscriptRevision.text)
        .join(
            TranscriptRevision,
            (TranscriptRevision.turn_id == TurnRow.id)
            & (TranscriptRevision.revision_no == TurnRow.current_revision_no),
        )
        .where(TurnRow.session_id == session_id, TurnRow.speaker == "learner")
        .order_by(TurnRow.sequence_no)
    )
    return [_Said(turn_id, text) for turn_id, text in rows.all()]


def first_uses(goals: list[str], said: list[_Said]) -> dict[str, uuid.UUID]:
    """For each goal, the first learner turn whose current text uses its pattern."""
    wanted = {g: grammar_catalog.BY_ID[g].pattern for g in goals if g in grammar_catalog.BY_ID}
    found: dict[str, uuid.UUID] = {}
    for line in said:
        if len(found) == len(wanted):
            break
        ids = {m.pattern.id for m in find_patterns(morphemes(line.text))}
        for goal, pattern in wanted.items():
            if goal not in found and pattern is not None and pattern.id in ids:
                found[goal] = line.turn_id
    return found


async def uses(db: AsyncSession, session: ConversationSession) -> dict[str, uuid.UUID]:
    if not session.grammar_goals:
        return {}
    said = await _learner_texts(db, session.id)
    return await asyncio.to_thread(first_uses, list(session.grammar_goals), said)


async def goals_out(db: AsyncSession, session: ConversationSession) -> list[GrammarGoalOut]:
    met = await uses(db, session)
    out = []
    for goal in session.grammar_goals:
        point = grammar_catalog.get(goal)
        if point is None:  # left the catalogue since
            continue
        out.append(
            GrammarGoalOut(
                point_id=point.id,
                label=point.label,
                label_ja=point.label_ja,
                example=point.example,
                example_en=point.example_en,
                met_turn_id=met.get(goal),
            )
        )
    return out


async def hints(db: AsyncSession, session: ConversationSession) -> tuple[GrammarGoalHint, ...]:
    """What the partner is told: the goals not yet met."""
    met = await uses(db, session)
    return tuple(
        GrammarGoalHint(label=point.label, label_ja=point.label_ja, example=point.example)
        for goal in session.grammar_goals
        if goal not in met and (point := grammar_catalog.get(goal)) is not None
    )


async def count_reviews(db: AsyncSession, session: ConversationSession) -> int:
    """At the end of a session: one ``good`` review for each met goal the learner has saved.
    Does not commit. A repeat changes nothing (the review ID is derived from session and item)."""
    met = await uses(db, session)
    if not met:
        return 0
    items = (
        await db.scalars(
            select(StudyItem)
            .where(
                StudyItem.owner_user_id == session.owner_user_id,
                StudyItem.kind == "grammar",
                StudyItem.entry_id.in_(list(met)),
            )
            .with_for_update()
        )
    ).all()
    now, counted = datetime.now(UTC), 0
    for item in items:
        review_id = uuid.uuid5(_REVIEW_NS, f"{session.id}:{item.id}")
        done = await db.scalar(
            select(StudyReview.id).where(
                StudyReview.owner_user_id == session.owner_user_id, StudyReview.client_review_id == review_id
            )
        )
        if done is not None:
            continue
        card = schedule.review(item.card, "good", now)
        item.card, item.due_at = card, schedule.due_at(card)
        item.reviews += 1
        db.add(
            StudyReview(
                owner_user_id=session.owner_user_id,
                item_id=item.id,
                client_review_id=review_id,
                rating="good",
                reviewed_at=now,
                due_after=item.due_at,
                source="conversation",
                session_id=session.id,
            )
        )
        counted += 1
    return counted
