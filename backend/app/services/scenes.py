"""Scenes and the scene manager (ADR 009).

A session starts with a scene (version 0). After each completed AI reply a
``manage_scene`` job (lane ``scene``) asks the scene manager what changed; the server checks and
applies its tool calls and stores the result as the next version. The partner's prompt gets the
latest version. Nothing here is on the reply path except one read of the latest version.
"""

from __future__ import annotations

import secrets
import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ConversationSession, SceneStateRow, SessionObjectivesRow, User
from app.db.models import Turn as TurnRow
from app.domain import scenes as scene_rules
from app.domain.happenings import NarrationKind
from app.domain.objectives import Objective
from app.domain.personas import persona_for, relationship, says_own_name
from app.domain.scenes import (
    Narration,
    Place,
    RestaurantScene,
    SceneState,
    Setting,
    ToolCall,
    needs_locating,
    new_scene,
)
from app.domain.setup import load_setup
from app.jobs.queue import enqueue
from app.providers.errors import ProviderError
from app.providers.fake import PROVIDER as FAKE_PROVIDER
from app.providers.protocols import SceneManager
from app.providers.types import ConversationTurn, SceneManagerInput
from app.schemas.dictionary import Ruby
from app.schemas.scenes import (
    MenuItemOut,
    MoveOfferOut,
    NarrationOut,
    ObjectiveOut,
    OrderLineOut,
    PartnerFeelingOut,
    PartnerOut,
    PlaceOut,
    RestaurantSceneOut,
    SceneManagerInfo,
    SessionObjectives,
    SessionScene,
    SettingOut,
    WrapUpOut,
)
from app.services import grammar_goals
from app.services.errors import DomainError
from app.services.turns import SessionNotActive, current_revision, heard_text
from app.text.tokens import words

KIND_MANAGE_SCENE = "manage_scene"
KIND_GENERATE_OBJECTIVES = "generate_objectives"
KIND_LOCATE_SCENE = "locate_scene"


async def start(db: AsyncSession, session: ConversationSession, *, max_attempts: int) -> None:
    """Store the starting scene of a new session. If the learner described the scene, a job reads
    from it where the characters are (ADR 022); nothing waits for that. Does not commit."""
    setup = load_setup(session.setup)
    state = new_scene(session.scenario, session.id, setup)
    db.add(SceneStateRow(session_id=session.id, version=0, state=state.model_dump(mode="json")))
    if needs_locating(session.scenario, setup):
        await enqueue(
            db,
            kind=KIND_LOCATE_SCENE,
            lane="scene",
            dedupe_key=f"{KIND_LOCATE_SCENE}:{session.id}",
            payload={"session_id": str(session.id)},
            max_attempts=max_attempts,
            priority=9,  # before the objectives and the first exchange, after the voice
        )


async def request_objectives(db: AsyncSession, session: ConversationSession, *, max_attempts: int) -> None:
    """The learner asked for objectives (ADR 011): a pending record and the job that writes it.
    Does not commit; the session never waits for the objectives."""
    db.add(SessionObjectivesRow(session_id=session.id, state="pending"))
    await enqueue(
        db,
        kind=KIND_GENERATE_OBJECTIVES,
        lane="scene",
        dedupe_key=f"{KIND_GENERATE_OBJECTIVES}:{session.id}",
        payload={"session_id": str(session.id)},
        max_attempts=max_attempts,
    )


async def objectives(db: AsyncSession, session_id: uuid.UUID) -> tuple[Objective, ...]:
    """The session's objectives once written; empty if none were asked for or still pending."""
    row = await db.get(SessionObjectivesRow, session_id)
    if row is None or row.state != "ready":
        return ()
    return tuple(Objective.model_validate(i) for i in row.items)


async def latest(db: AsyncSession, session_id: uuid.UUID) -> SceneStateRow | None:
    return await db.scalar(
        select(SceneStateRow)
        .where(SceneStateRow.session_id == session_id)
        .order_by(SceneStateRow.version.desc())
        .limit(1)
    )


async def latest_state(db: AsyncSession, session_id: uuid.UUID) -> SceneState | None:
    row = await latest(db, session_id)
    return SceneState.model_validate(row.state) if row else None


async def enqueue_manage(
    db: AsyncSession, session_id: uuid.UUID, reply_id: uuid.UUID, *, max_attempts: int
) -> None:
    """Queue the scene manager for a just-completed AI reply. Does not commit."""
    await enqueue(
        db,
        kind=KIND_MANAGE_SCENE,
        lane="scene",
        dedupe_key=f"{KIND_MANAGE_SCENE}:{reply_id}",
        payload={"session_id": str(session_id), "turn_id": str(reply_id)},
        max_attempts=max_attempts,
    )


async def narration_due(
    db: AsyncSession, session_id: uuid.UUID, state: SceneState, *, events: int, actions: int
) -> NarrationKind | None:
    """What may be narrated after the latest reply: an outside event after ``events`` AI replies
    without one, else something the partner does after ``actions`` replies without any line.
    Counting here, not in the model, keeps both occasional."""
    happened = [n for n in state.narrations if n.kind == "event"]
    if events > 0 and await _replies_since(db, session_id, happened) >= events:
        return "event"
    if actions > 0 and await _replies_since(db, session_id, state.narrations) >= actions:
        return "character"
    return None


async def _replies_since(db: AsyncSession, session_id: uuid.UUID, lines: Sequence[Narration]) -> int:
    """AI replies since the one the last of ``lines`` followed, or since the session started."""
    after = -1
    if lines:
        last = await db.get(TurnRow, uuid.UUID(lines[-1].after_turn_id))
        after = last.sequence_no if last else -1
    replies = await db.scalar(
        select(func.count())
        .select_from(TurnRow)
        .where(
            TurnRow.session_id == session_id,
            TurnRow.speaker == "assistant",
            TurnRow.status == "completed",
            TurnRow.sequence_no > after,
        )
    )
    return replies or 0


_HONORIFICS = ("さん", "様", "先生", "くん", "君", "ちゃん")


async def partner_subject(db: AsyncSession, session: ConversationSession) -> str | None:
    """What the learner would call the partner in a line about them; None if nothing fits."""
    partner = await partner_out(db, session)
    if partner.name is None:
        return "店員さん" if session.scenario == "restaurant" else None
    if partner.relationship == "friend" or partner.name.endswith(
        ("さん", "様", "先生", "くん", "君", "ちゃん")
    ):
        return partner.name
    return f"{partner.name}さん"


async def load_turns(
    db: AsyncSession, session_id: uuid.UUID, *, upto_sequence_no: int, limit: int
) -> list[ConversationTurn]:
    """The conversation as the learner had it, up to and including the given turn (learner
    turns at their current revision, AI replies as far as they were heard)."""
    rows = (
        await db.scalars(
            select(TurnRow)
            .where(TurnRow.session_id == session_id, TurnRow.sequence_no <= upto_sequence_no)
            .order_by(TurnRow.sequence_no.desc())
            .limit(limit * 2)
        )
    ).all()
    turns: list[ConversationTurn] = []
    for turn in reversed(rows):
        if turn.speaker == "learner":
            if turn.status != "completed":
                continue
            revision = await current_revision(db, turn)
            if revision is not None and revision.text.strip():
                turns.append(ConversationTurn(speaker="learner", text=revision.text))
        elif turn.status == "completed" or turn.ai_interrupted_at is not None:
            text = await heard_text(db, turn)
            if text:
                turns.append(
                    ConversationTurn(
                        speaker="assistant", text=text, interrupted=turn.ai_interrupted_at is not None
                    )
                )
    return turns[-limit:]


def _restaurant_out(scene: RestaurantScene) -> RestaurantSceneOut:
    items = {i.id: i for i in scene.menu}
    return RestaurantSceneOut(
        shop_name=scene.shop_name,
        shop_reading=scene.shop_reading,
        shop_type=scene.shop_type,
        menu=[MenuItemOut.model_validate(i.model_dump()) for i in scene.menu],
        order=[
            OrderLineOut(
                item_id=line.item_id,
                name=items[line.item_id].name if line.item_id in items else line.item_id,
                quantity=line.quantity,
                line_total=line.quantity * (items[line.item_id].price if line.item_id in items else 0),
            )
            for line in scene.order
        ],
        total=scene.total(),
        stage=scene.stage,
    )


def _ruby(text: str) -> list[Ruby]:
    return [Ruby(text=r.text, reading=r.reading) for w in words(text) for r in w.ruby]


def _place_out(place: Place | None) -> PlaceOut | None:
    if place is None:
        return None
    return PlaceOut(ja=place.ja, en=place.en, ruby=_ruby(place.ja))


def _setting_out(setting: Setting | None) -> SettingOut | None:
    if setting is None:
        return None
    return SettingOut(
        together=setting.together is not None,
        learner=_place_out(setting.learner),
        partner=_place_out(setting.partner),
    )


def _info(provider: str | None, model_id: str | None, prompt_version: str | None) -> SceneManagerInfo | None:
    if not provider:
        return None
    return SceneManagerInfo(
        provider=provider,
        model_id=model_id or "",
        prompt_version=prompt_version,
        is_fixture=provider == FAKE_PROVIDER,
    )


async def objectives_out(
    db: AsyncSession, session_id: uuid.UUID, state: SceneState | None
) -> SessionObjectives | None:
    row = await db.get(SessionObjectivesRow, session_id)
    if row is None:
        return None
    met = {m.objective_id: m.turn_id for m in state.objectives_met} if state else {}
    return SessionObjectives(
        state="ready" if row.state == "ready" else "pending",
        source="model" if row.source == "model" else "template" if row.source == "template" else None,
        items=[
            ObjectiveOut(
                id=o.id,
                text=o.text,
                met=o.id in met,
                met_turn_id=uuid.UUID(met[o.id]) if o.id in met else None,
            )
            for o in (Objective.model_validate(i) for i in row.items)
        ],
        generator=_info(row.provider, row.model_id, row.prompt_version),
    )


async def partner_out(db: AsyncSession, session: ConversationSession) -> PartnerOut:
    """What the learner knows about the partner. Read from the conversation itself, so a name in
    a part they did not hear, or in a reply they replaced (ADR 016), is not known."""
    setup = load_setup(session.setup)
    persona = persona_for(session.scenario, session.id, setup)
    known_as = relationship(session.scenario, session.register, setup)
    # The learner also knows a name they chose themselves.
    named = known_as != "stranger" or bool(setup and setup.partner_name)
    if not named:
        replies = await db.scalars(
            select(TurnRow)
            .where(
                TurnRow.session_id == session.id,
                TurnRow.speaker == "assistant",
                TurnRow.status == "completed",
            )
            .order_by(TurnRow.sequence_no)
        )
        for reply in replies.all():
            if says_own_name(persona, await heard_text(db, reply)):
                named = True
                break
    just_met = known_as == "stranger" and session.scenario == "free_conversation" and not persona.described
    return PartnerOut(
        relationship=known_as,
        name=persona.name if named else None,
        reading=(persona.reading or None) if named else None,
        about="Someone you have just met" if just_met else persona.about,
    )


class NoSuchOffer(DomainError):
    code = "no_such_offer"
    status_code = 409


async def answer_move(
    db: AsyncSession, owner: User, session_id: uuid.UUID, *, after_turn_id: uuid.UUID, go: bool
) -> SessionScene:
    """The learner's answer to the open offer to go somewhere (ADR 023)."""
    from app.services.sessions import _load

    # The session lock orders this against the scene manager storing its next version.
    session = await _load(db, owner, session_id, for_update=True)
    try:
        if session.status != "active":
            raise SessionNotActive(f"session is {session.status}")
        row = await latest(db, session.id)
        state = SceneState.model_validate(row.state) if row else SceneState()
        if row is None or not state.move_offer or state.move_offer.after_turn_id != str(after_turn_id):
            raise NoSuchOffer("this offer is no longer open")
        reply = await db.get(TurnRow, after_turn_id)
        # Once someone has said something else, the line would appear out of order; and there is
        # at most one line per reply.
        spoken_since = reply is None or await db.scalar(
            select(TurnRow.id)
            .where(TurnRow.session_id == session.id, TurnRow.sequence_no > reply.sequence_no)
            .limit(1)
        )
        row.state = scene_rules.answer_move(state, go=go, narrate=not spoken_since).model_dump(mode="json")
        row.calls = [
            *row.calls,
            {"name": "learner_answer", "arguments": {"go": go}, "ok": True, "note": "by the learner"},
        ]
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return await session_scene(db, owner, session_id)


class NothingToDirect(DomainError):
    code = "nothing_to_direct"
    status_code = 409


class CannotDirect(DomainError):
    code = "cannot_direct"
    status_code = 409


class DirectionUnavailable(DomainError):
    code = "direction_unavailable"
    status_code = 503


DIRECTION_HISTORY_TURNS = 6


def draw_chance() -> dict[str, str | int]:
    """Fair draws for anything in a learner's action left to luck (ADR 034): a language model
    choosing "at random" favours some outcomes, so the server draws and the model must use them."""
    return {
        "coin": secrets.choice(("表 (heads)", "裏 (tails)")),
        "die": secrets.randbelow(6) + 1,
        "die2": secrets.randbelow(6) + 1,
        "percent": secrets.randbelow(100) + 1,
    }


def luck_problem(calls: tuple[ToolCall, ...], chance: dict[str, str | int] | None) -> str | None:
    """Why an outcome does not keep to the server's draw, or None. With odds stated, the attempt
    succeeds exactly when the drawn percent is at most the odds."""
    narrate = next((c for c in calls if c.name == "narrate"), None)
    if narrate is None or chance is None or narrate.arguments.get("odds") is None:
        return None
    try:
        odds = int(narrate.arguments["odds"])
    except (TypeError, ValueError):
        return "odds must be a whole number from 1 to 99."
    if not 1 <= odds <= 99:
        return "odds must be a whole number from 1 to 99."
    percent = int(chance["percent"])
    should = percent <= odds
    if narrate.arguments.get("succeeds") is not should:
        verdict = "succeed" if should else "fail"
        return f"with odds {odds} and percent {percent} the attempt must {verdict}; say so in the line."
    return None


async def direct(
    db: AsyncSession,
    owner: User,
    session_id: uuid.UUID,
    wish: str,
    manager: SceneManager,
    *,
    acting: bool = False,
    chance: dict[str, str | int] | None = None,
) -> SessionScene:
    """The learner's /scene wish (ADR 029): the scene manager turns it into a line after the latest
    reply, and a move if it takes them somewhere. With ``acting`` (/do, ADR 034) it is something
    the learner does, and the line says how it turns out, using the server's ``chance`` draws for
    luck. The partner notices it with the next reply."""
    from app.services.sessions import _load

    session = await _load(db, owner, session_id)
    if session.status != "active":
        raise SessionNotActive(f"session is {session.status}")
    reply = await db.scalar(
        select(TurnRow)
        .where(
            TurnRow.session_id == session.id,
            TurnRow.speaker == "assistant",
            TurnRow.status == "completed",
        )
        .order_by(TurnRow.sequence_no.desc())
        .limit(1)
    )
    row = await latest(db, session.id)
    if reply is None or row is None:
        raise NothingToDirect("start talking first: a direction follows your partner's reply")
    setup = load_setup(session.setup)
    persona = persona_for(session.scenario, session.id, setup)
    turns = await load_turns(
        db, session.id, upto_sequence_no=reply.sequence_no, limit=DIRECTION_HISTORY_TURNS
    )
    context = SceneManagerInput(
        session_id=str(session.id),
        scenario=session.scenario,
        target_register=session.register,
        state=SceneState.model_validate(row.state),
        tools=tuple(scene_rules.act_tools() if acting else scene_rules.direction_tools()),
        turns=tuple(turns),
        skill_level=session.skill_level,
        situation=setup.situation if setup else None,
        partner=f"{persona.name}, {persona.described or persona.who}",
        direction=wish,
        acting=acting,
        chance=(chance or draw_chance()) if acting else None,
    )
    reply_id = reply.id
    await db.commit()  # nothing held while the model writes
    try:
        output = await manager.manage(context)
        unfair = luck_problem(output.calls, context.chance) if acting else None
        if unfair:  # once more, told why; then give up rather than show an unfair result
            output = await manager.manage(context.model_copy(update={"refused": unfair}))
            if luck_problem(output.calls, context.chance):
                raise DirectionUnavailable("no fair outcome could be decided; try again")
    except ProviderError as exc:
        raise DirectionUnavailable("the scene manager could not be reached; try again") from exc
    refused = next((c for c in output.calls if c.name == "cannot_do"), None)
    if refused is not None:
        raise CannotDirect(str(refused.arguments.get("reason") or "that cannot happen here"))

    session = await _load(db, owner, session_id, for_update=True)  # ordered against the scene job
    try:
        row = await latest(db, session.id)
        if row is None:
            raise NothingToDirect("the scene is gone")
        state = SceneState.model_validate(row.state)
        new, applied = scene_rules.apply_calls(
            state, output.calls, reply_turn_id=str(reply_id), narration="direction", repeat_ok=acting
        )
        if not any(a.ok and a.name in ("narrate", "set_setting") for a in applied):
            notes = "; ".join(a.note for a in applied if not a.ok) or "nothing came of it"
            raise CannotDirect(f"the scene manager could not do that ({notes})")
        # A direction does not close what is on screen, unless it moved them.
        moved = new.setting != state.setting
        said = any(
            n.kind == "direction" and n.after_turn_id == str(reply_id) for n in new.narrations
        ) and len(new.narrations) > len(state.narrations)
        place = new.setting.learner if new.setting else None
        if moved and not said and place is not None:  # a move is shown in the conversation too
            line = Narration(
                kind="direction",
                text=scene_rules.move_text(place),
                after_turn_id=str(reply_id),
                en=scene_rules.move_english(place),
            )
            new = new.model_copy(update={"narrations": (*new.narrations, line)})
        kept = new.model_copy(
            update={"wrap_up": state.wrap_up, "move_offer": None if moved else state.move_offer}
        )
        row.state = kept.model_dump(mode="json")
        row.calls = [
            *row.calls,
            {
                "name": "learner_action" if acting else "learner_direction",
                "arguments": {"action": wish, "chance": context.chance} if acting else {"wish": wish},
                "ok": True,
                "note": "by the learner",
            },
            *(a.as_json() for a in applied),
        ]
        await db.commit()
    except BaseException:
        await db.rollback()
        raise
    return await session_scene(db, owner, session_id)


async def session_scene(db: AsyncSession, owner: User, session_id: uuid.UUID) -> SessionScene:
    from app.services.sessions import _load

    session = await _load(db, owner, session_id)
    row = await latest(db, session.id)
    partner = await partner_out(db, session)
    if row is None:
        return SessionScene(
            session_id=session.id,
            partner=partner,
            version=None,
            source_turn_id=None,
            restaurant=None,
            setting=None,
            move_offer=None,
            wrap_up=None,
            narrations=[],
            manager=None,
            updated_at=None,
            objectives=await objectives_out(db, session.id, None),
            grammar_goals=await grammar_goals.goals_out(db, session),
        )
    state = SceneState.model_validate(row.state)
    return SessionScene(
        session_id=session.id,
        partner=partner,
        version=row.version,
        source_turn_id=row.source_turn_id,
        restaurant=_restaurant_out(state.restaurant) if state.restaurant else None,
        setting=_setting_out(state.setting),
        move_offer=MoveOfferOut(place=place, after_turn_id=uuid.UUID(state.move_offer.after_turn_id))
        if state.move_offer and (place := _place_out(state.move_offer.place))
        else None,
        wrap_up=WrapUpOut(reason=state.wrap_up.reason, after_turn_id=uuid.UUID(state.wrap_up.after_turn_id))
        if state.wrap_up
        else None,
        feeling=PartnerFeelingOut(
            feeling=state.feeling.feeling, after_turn_id=uuid.UUID(state.feeling.after_turn_id)
        )
        if state.feeling
        else None,
        narrations=[
            NarrationOut(
                kind=n.kind,
                text=n.text,
                ruby=_ruby(n.text),
                after_turn_id=uuid.UUID(n.after_turn_id),
                en=n.en,
            )
            for n in state.narrations
        ],
        manager=_info(row.provider, row.model_id, row.prompt_version),
        updated_at=row.created_at,
        objectives=await objectives_out(db, session.id, state),
        grammar_goals=await grammar_goals.goals_out(db, session),
    )
