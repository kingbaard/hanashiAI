"""Owner-scoped session repository and lifecycle state machine (FR-003, FR-004).

Every query filters by ``owner_user_id``. With no authentication (ADR 002) the owner
is always the demo user, but the owner is still passed explicitly so adding real
users later only changes how the current user is resolved.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ConversationSession, SceneStateRow, Turn, User
from app.domain.catalog import SCENARIOS_BY_ID
from app.domain.styles import needs_adapter
from app.domain.voices import Voice
from app.providers.fake import PROVIDER as FAKE_PROVIDER
from app.schemas.sessions import Session, SessionCreate, style_registers
from app.services import grammar_goals, scenes, session_title, story, study
from app.services.errors import DomainError, InvalidTransition, NotFound
from app.services.session_summary import enqueue_summary
from app.services.turns import request_opening
from app.services.users import get_skill_level
from app.services.voices import choosing_voice, start_casting

Action = Literal["pause", "resume", "end"]

# action -> (allowed source states, target state). Repeating an action whose target
# equals the current state is a no-op (safe client retries).
TRANSITIONS: dict[Action, tuple[frozenset[str], str]] = {
    "pause": (frozenset({"active"}), "paused"),
    "resume": (frozenset({"paused"}), "active"),
    "end": (frozenset({"active", "paused"}), "ended"),
}
VISIBLE_STATUSES = ("active", "paused", "ended")


async def _turn_counts(db: AsyncSession, ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    if not ids:
        return {}
    rows = await db.execute(
        select(Turn.session_id, func.count()).where(Turn.session_id.in_(ids)).group_by(Turn.session_id)
    )
    return {sid: n for sid, n in rows}


async def _places(db: AsyncSession, session_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, dict[str, str]]:
    """Where the partner is in each session's latest scene version, if known (one query)."""
    if not session_ids:
        return {}
    rows = await db.execute(
        select(SceneStateRow.session_id, SceneStateRow.state["setting"]["partner"])
        .where(SceneStateRow.session_id.in_(session_ids))
        .distinct(SceneStateRow.session_id)
        .order_by(SceneStateRow.session_id, SceneStateRow.version.desc())
    )
    places: dict[uuid.UUID, dict[str, str]] = {}
    for session_id, place in rows.all():
        if isinstance(place, dict) and isinstance(place.get("ja"), str) and isinstance(place.get("en"), str):
            places[session_id] = {"ja": place["ja"], "en": place["en"]}
    return places


def _to_schema(s: ConversationSession, turn_count: int, place: dict[str, str] | None = None) -> Session:
    return Session.model_validate(
        {
            "id": s.id,
            "scenario": s.scenario,
            "register": s.register,
            "skill_level": s.skill_level,
            "speaking_style": s.speaking_style,
            "title": (
                {
                    "text": s.title,
                    "provider": s.title_provider,
                    "model_id": s.title_model_id,
                    "prompt_version": s.title_prompt_version,
                    "is_fixture": s.title_provider == FAKE_PROVIDER,
                    "generated_at": s.title_generated_at,
                    "source_turns": s.title_source_turns,
                }
                if s.title is not None
                else None
            ),
            "setup": s.setup,
            "grammar_goals": s.grammar_goals or [],
            "choosing_voice": choosing_voice(s),
            "status": s.status,
            "turn_count": turn_count,
            "place": place,
            "created_at": s.created_at,
            "updated_at": s.updated_at,
            "ended_at": s.ended_at,
        }
    )


async def _load(
    db: AsyncSession, owner: User, session_id: uuid.UUID, *, for_update: bool = False
) -> ConversationSession:
    stmt = select(ConversationSession).where(
        ConversationSession.id == session_id,
        ConversationSession.owner_user_id == owner.id,
        ConversationSession.status.in_(VISIBLE_STATUSES),
    )
    if for_update:
        stmt = stmt.with_for_update()
    session = await db.scalar(stmt)
    if session is None:
        raise NotFound("session not found")
    return session


class StyleUnavailable(DomainError):
    code = "style_unavailable"
    status_code = 422


def style_available(style_id: str, style_models: Mapping[str, str]) -> bool:
    """The base model speaks ``standard`` and prompt-only styles (ADR 020); any other style needs
    its adapter configured (ADR 007)."""
    return not needs_adapter(style_id) or bool(style_models.get(style_id))


async def create_session(
    db: AsyncSession,
    owner: User,
    body: SessionCreate,
    *,
    style_models: Mapping[str, str],
    voices: Sequence[Voice] = (),
    max_attempts: int = 2,
) -> Session:
    scenario = SCENARIOS_BY_ID[body.scenario]  # validated by the schema
    if not style_available(body.speaking_style, style_models):
        raise StyleUnavailable(
            f"no adapter is configured for speaking style {body.speaking_style!r} on this server"
        )
    session = ConversationSession(
        owner_user_id=owner.id,
        scenario=scenario.id,
        register=body.register_ or style_registers(scenario.id, body.speaking_style)[0],
        speaking_style=body.speaking_style,
        skill_level=await get_skill_level(db, owner),
        setup=body.setup.model_dump(mode="json") if body.setup and not body.setup.empty else None,
        grammar_goals=grammar_goals.check_goals(body.grammar_goals),
        status="active",
    )
    db.add(session)
    await db.flush()  # session.id seeds the scene
    await scenes.start(db, session, max_attempts=max_attempts)
    await start_casting(db, session, voices, max_attempts=max_attempts)
    if body.objectives:
        await scenes.request_objectives(db, session, max_attempts=max_attempts)
    if body.first_speaker == "partner":
        await request_opening(db, session, max_attempts=max_attempts)
    await db.commit()
    await db.refresh(session)
    return _to_schema(session, int(body.first_speaker == "partner"))


async def list_sessions(db: AsyncSession, owner: User, *, limit: int) -> list[Session]:
    rows = (
        await db.scalars(
            select(ConversationSession)
            .where(
                ConversationSession.owner_user_id == owner.id,
                ConversationSession.status.in_(VISIBLE_STATUSES),
            )
            .order_by(ConversationSession.created_at.desc(), ConversationSession.id.desc())
            .limit(limit)
        )
    ).all()
    ids = [s.id for s in rows]
    counts, places = await _turn_counts(db, ids), await _places(db, ids)
    return [_to_schema(s, counts.get(s.id, 0), places.get(s.id)) for s in rows]


async def get_session(db: AsyncSession, owner: User, session_id: uuid.UUID) -> Session:
    session = await _load(db, owner, session_id)
    return _to_schema(session, (await _turn_counts(db, [session.id])).get(session.id, 0))


async def transition(
    db: AsyncSession, owner: User, session_id: uuid.UUID, action: Action, *, max_attempts: int
) -> Session:
    """Ending a session queues its conversation summary in the same transaction (FR-120); the
    request does not wait for it."""
    sources, target = TRANSITIONS[action]
    session = await _load(db, owner, session_id, for_update=True)
    current = session.status
    if current != target and current not in sources:
        await db.commit()  # releases the row lock; nothing changed
        raise InvalidTransition(f"cannot {action} a session that is {current}")
    if current != target:
        session.status = target
        if target == "ended":
            session.ended_at = datetime.now(UTC)
            await enqueue_summary(db, session, max_attempts=max_attempts)
            await session_title.on_end(db, session, max_attempts=max_attempts)
            await study.enqueue_suggestions(db, session, max_attempts=max_attempts)
            await grammar_goals.count_reviews(db, session)
            await story.enqueue_review(db, session, max_attempts=max_attempts)
    # Commit also when unchanged (idempotent repeat). expire_on_commit=False keeps
    # the loaded row usable afterwards; refresh picks up the server-side updated_at.
    await db.commit()
    if current != target:
        await db.refresh(session)
    return _to_schema(session, (await _turn_counts(db, [session.id])).get(session.id, 0))
