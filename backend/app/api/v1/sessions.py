from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response, status

from app.api.deps import CurrentUser, DbSession
from app.api.errors import error_responses
from app.domain.happenings import NarrationKind
from app.providers.protocols import DictionaryProvider
from app.schemas.export import SessionExport
from app.schemas.insights import SessionAnalyses, SessionGrammar, SessionVocabulary
from app.schemas.scenes import MoveAnswer, SceneAction, SceneActResult, SceneDirection, SessionScene
from app.schemas.sessions import Session, SessionCreate, SessionList
from app.schemas.story import StoryReviewOut
from app.schemas.summary import SessionSummary
from app.schemas.turns import SuggestionRequest, Suggestions
from app.schemas.voices import SessionVoices, VoiceChoice
from app.services import (
    deletion,
    export,
    scenes,
    session_insights,
    session_summary,
    sessions,
    story,
    suggestions,
    turns,
    voices,
)

router = APIRouter(prefix="/sessions", tags=["sessions"])


@router.get("", response_model=SessionList, operation_id="listSessions", responses=error_responses(503))
async def list_sessions(
    db: DbSession, user: CurrentUser, limit: Annotated[int, Query(ge=1, le=100)] = 50
) -> SessionList:
    """The current user's sessions, newest first."""
    return SessionList(items=await sessions.list_sessions(db, user, limit=limit))


@router.post(
    "",
    response_model=Session,
    status_code=status.HTTP_201_CREATED,
    operation_id="createSession",
    responses=error_responses(403, 503),
)
async def create_session(request: Request, body: SessionCreate, db: DbSession, user: CurrentUser) -> Session:
    """Start a session. Skill level is copied from the profile at creation time. A speaking style
    other than ``standard`` needs its adapter configured (422 ``style_unavailable`` otherwise).
    With ``objectives`` the session starts at once and its objectives are written in the
    background (ADR 011; see ``GET /sessions/{id}/scene``)."""
    settings = request.app.state.settings
    return await sessions.create_session(
        db,
        user,
        body,
        style_models=settings.conversation_style_models,
        voices=request.app.state.providers.tts_voices,
        max_attempts=2,
    )


@router.get(
    "/{session_id}", response_model=Session, operation_id="getSession", responses=error_responses(404, 503)
)
async def get_session(session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> Session:
    return await sessions.get_session(db, user, session_id)


@router.delete(
    "/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    operation_id="deleteSession",
    responses=error_responses(403, 404, 503),
)
async def delete_session(session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> Response:
    """Delete a session with its recordings, transcripts, replies and analyses (M8; FR-100).

    The session disappears from every endpoint at once (404 afterwards); a background job then
    removes the audio files and the stored data, retrying until it succeeds. Not reversible."""
    await deletion.delete_session(db, user, session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _lifecycle(action: sessions.Action, summary: str) -> None:
    async def handler(request: Request, session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> Session:
        settings = request.app.state.settings
        return await sessions.transition(db, user, session_id, action, max_attempts=settings.job_max_attempts)

    handler.__doc__ = summary
    router.add_api_route(
        f"/{{session_id}}/{action}",
        handler,
        methods=["POST"],
        response_model=Session,
        operation_id=f"{action}Session",
        name=f"{action}_session",
        responses=error_responses(403, 404, 409, 503),
    )


_lifecycle("pause", "Pause an active session. Repeating on a paused session is a no-op.")
_lifecycle("resume", "Resume a paused session. Repeating on an active session is a no-op.")
_lifecycle("end", "End an active or paused session. Ended sessions stay readable; repeating is a no-op.")


@router.get(
    "/{session_id}/analyses",
    response_model=SessionAnalyses,
    operation_id="getSessionAnalyses",
    responses=error_responses(404, 503),
)
async def get_session_analyses(session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> SessionAnalyses:
    """Every learner reply's current-revision analysis, in order (M7; FR-042). Same rules as
    getTurnAnalysis: findings of replaced revisions are never returned; poll while any reply is
    ``pending`` or ``stale``."""
    return await session_insights.session_analyses(db, user, session_id)


@router.get(
    "/{session_id}/vocabulary",
    response_model=SessionVocabulary,
    operation_id="getSessionVocabulary",
    responses=error_responses(404, 503),
)
async def get_session_vocabulary(
    request: Request, session_id: uuid.UUID, db: DbSession, user: CurrentUser
) -> SessionVocabulary:
    """Content words of the learner's replies with dictionary form, reading, part of speech and
    the first local dictionary candidate; each occurrence links to its reply span (M7; FR-050)."""
    dictionary: DictionaryProvider = request.app.state.providers.dictionary
    return await session_insights.session_vocabulary(db, user, session_id, dictionary)


@router.get(
    "/{session_id}/grammar",
    response_model=SessionGrammar,
    operation_id="getSessionGrammar",
    responses=error_responses(404, 503),
)
async def get_session_grammar(session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> SessionGrammar:
    """Grammar constructions found in the learner's replies by fixed tokenizer rules, each linked
    to its spans (M7; FR-060). Use is not a correctness judgement; see the reply analyses."""
    return await session_insights.session_grammar(db, user, session_id)


@router.get(
    "/{session_id}/voices",
    response_model=SessionVoices,
    operation_id="getSessionVoices",
    responses=error_responses(404, 503),
)
async def get_session_voices(
    request: Request, session_id: uuid.UUID, db: DbSession, user: CurrentUser
) -> SessionVoices:
    """The voices the partner can have and the one that fits them (ADR 019). While ``state`` is
    ``pending`` a voice for a described partner is still being matched; poll again."""
    return await voices.session_voices(db, user, session_id, request.app.state.providers.tts_voices)


@router.post(
    "/{session_id}/voice",
    response_model=Session,
    operation_id="chooseSessionVoice",
    responses=error_responses(403, 404, 409, 503),
)
async def choose_session_voice(
    request: Request, session_id: uuid.UUID, body: VoiceChoice, db: DbSession, user: CurrentUser
) -> Session:
    """Confirm the partner's voice and begin (ADR 019). If the partner speaks first, their line
    is spoken from here on. 422 ``unknown_voice`` for a voice that is not offered."""
    return await voices.choose_voice(
        db,
        user,
        session_id,
        body.voice,
        request.app.state.providers.tts_voices,
        max_attempts=request.app.state.settings.job_max_attempts,
        friends=body.friend_voice,
    )


@router.get(
    "/{session_id}/scene",
    response_model=SessionScene,
    operation_id="getSessionScene",
    responses=error_responses(404, 503),
)
async def get_session_scene(session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> SessionScene:
    """The session's scene as last recorded by the scene manager (ADR 009): the setting, the
    order and bill (computed by the server), the stage, and a wrap-up offer if the partner ended
    the conversation. Poll after each AI reply until ``source_turn_id`` is that reply."""
    return await scenes.session_scene(db, user, session_id)


@router.delete(
    "/{session_id}/scene/narrations",
    response_model=SessionScene,
    operation_id="deleteNarration",
    responses=error_responses(403, 404),
)
async def delete_narration(
    session_id: uuid.UUID,
    after_turn_id: uuid.UUID,
    kind: NarrationKind,
    db: DbSession,
    user: CurrentUser,
    text: Annotated[str | None, Query(max_length=200)] = None,
) -> SessionScene:
    """Delete a narrated line after the reply ``after_turn_id`` (ADR 045): what the partner did
    (``character``), what happened (``event``), a move (``move``), or how the learner's own action
    or wish turned out (``direction``). With ``text``, only the line with that text; without, every
    line of that kind there. It is gone from the scene for the learner and the partner, with any
    consequence it started; what it changed (where people are, an order) stays. Deleting a line
    that is not there changes nothing. Returns the scene."""
    return await scenes.delete_narration(
        db, user, session_id, after_turn_id=after_turn_id, kind=kind, text=text
    )


@router.post(
    "/{session_id}/scene/move",
    response_model=SessionScene,
    operation_id="answerMoveOffer",
    responses=error_responses(403, 404, 409, 503),
)
async def answer_move_offer(
    session_id: uuid.UUID, body: MoveAnswer, db: DbSession, user: CurrentUser
) -> SessionScene:
    """Go where the scene's ``move_offer`` names, or stay (ADR 023). 409 ``no_such_offer`` once
    it was answered or the conversation has moved on."""
    return await scenes.answer_move(db, user, session_id, after_turn_id=body.after_turn_id, go=body.go)


@router.post(
    "/{session_id}/scene/direct",
    response_model=SessionScene,
    operation_id="directScene",
    responses=error_responses(403, 404, 409, 503),
)
async def direct_scene(
    session_id: uuid.UUID, body: SceneDirection, request: Request, db: DbSession, user: CurrentUser
) -> SessionScene:
    """The learner's /scene wish (ADR 029): the scene manager makes it happen after the latest
    reply. 409 ``nothing_to_direct`` before the partner has replied, or ``cannot_direct`` with
    the manager's reason; 503 ``direction_unavailable``."""
    return await scenes.direct(
        db, user, session_id, body.wish.strip(), request.app.state.providers.scene_manager
    )


@router.post(
    "/{session_id}/scene/act",
    response_model=SceneActResult,
    operation_id="actInScene",
    responses=error_responses(403, 404, 409, 503),
)
async def act_in_scene(
    session_id: uuid.UUID, body: SceneAction, request: Request, db: DbSession, user: CurrentUser
) -> SceneActResult:
    """Something the learner does (/do, ADR 034): the scene manager says how it turns out, in a line
    after the latest reply. Anything left to luck (a coin, dice, odds) comes from draws the server
    makes, not from the model. Then the partner decides whether to react aloud at once
    (``reaction_turn_id``) or to wait for the learner. Errors as for ``/scene/direct``."""
    providers, settings = request.app.state.providers, request.app.state.settings
    scene, responds = await scenes.act(db, user, session_id, body.action.strip(), providers.scene_manager)
    # If it concerns the partner they may act on it at once, such as calling the police (ADR 039).
    response = (
        await scenes.respond(
            db, user, session_id, providers.scene_manager, adult_content=settings.adult_content
        )
        if responds
        else None
    )
    reaction = await turns.react(
        db,
        scene.session_id,
        providers.conversation,
        history_turns=settings.conversation_history_turns,
        history_chars=settings.conversation_history_chars,
        max_attempts=settings.job_max_attempts,
        responded=response is not None,
        adult_content=settings.adult_content,
        exchanges=settings.partner_exchanges,
        said=body.action,
    )
    return SceneActResult(scene=response or scene, reaction_turn_id=reaction)


@router.post(
    "/{session_id}/scene/poke",
    response_model=SceneActResult,
    operation_id="pokePartner",
    responses=error_responses(403, 404, 409, 503),
)
async def poke_partner(
    session_id: uuid.UUID,
    request: Request,
    db: DbSession,
    user: CurrentUser,
    who: Literal["partner", "second"] | None = None,
) -> SceneActResult:
    """The learner's /poke (ADR 037): the partner does something that suits the moment, first anything
    they said they would do, shown as their action after the latest reply; then they may say
    something with it (``reaction_turn_id``). 409 ``nothing_to_direct`` before the partner has
    replied, ``cannot_direct`` if nothing fitting was found or ``who`` is ``second`` with one
    partner; 503 ``direction_unavailable``. In a group scene ``who`` picks which of the two acts
    (ADR 048); unset: whoever fits."""
    providers, settings = request.app.state.providers, request.app.state.settings
    scene = await scenes.poke(
        db, user, session_id, providers.scene_manager, adult_content=settings.adult_content, who=who
    )
    reaction = await turns.react(
        db,
        scene.session_id,
        providers.conversation,
        history_turns=settings.conversation_history_turns,
        history_chars=settings.conversation_history_chars,
        max_attempts=settings.job_max_attempts,
        poked=True,
        adult_content=settings.adult_content,
        exchanges=settings.partner_exchanges,
    )
    return SceneActResult(scene=scene, reaction_turn_id=reaction)


@router.get(
    "/{session_id}/story",
    response_model=StoryReviewOut,
    operation_id="getStoryReview",
    responses=error_responses(403, 404, 409),
)
async def get_story_review(session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> StoryReviewOut:
    """The review of a storytelling session (ADR 036): ``waiting`` until it ends, then written in the
    background. 409 ``not_storytelling`` for other scenarios."""
    return await story.review(db, user, session_id)


@router.post(
    "/{session_id}/story/again",
    response_model=StoryReviewOut,
    operation_id="reviewStoryAgain",
    responses=error_responses(403, 404, 409),
)
async def review_story_again(
    session_id: uuid.UUID, request: Request, db: DbSession, user: CurrentUser
) -> StoryReviewOut:
    """Write the story review again, after a failure or an edit (ADR 036). 409 before the session
    has ended."""
    return await story.ask_again(
        db, user, session_id, max_attempts=request.app.state.settings.job_max_attempts
    )


@router.post(
    "/{session_id}/suggestions",
    response_model=Suggestions,
    operation_id="suggestReplies",
    responses=error_responses(403, 404, 409, 503),
)
async def suggest_replies(
    session_id: uuid.UUID,
    request: Request,
    db: DbSession,
    user: CurrentUser,
    body: SuggestionRequest | None = None,
) -> Suggestions:
    """Three things the learner could say now (/suggest), or three ways to say ``want_to_say``
    (/say), ADR 029. Made by the analysis model on request; nothing is stored."""
    want = ((body.want_to_say if body else None) or "").strip() or None
    return await suggestions.suggest(
        db, user, session_id, request.app.state.providers.analysis, want_to_say=want
    )


@router.get(
    "/{session_id}/summary",
    response_model=SessionSummary,
    operation_id="getSessionSummary",
    responses=error_responses(404, 503),
)
async def get_session_summary(session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> SessionSummary:
    """The conversation summary of an ended session, for its current replies and analyses only
    (M8; FR-040–043, FR-120). Poll while ``pending`` or ``stale``."""
    return await session_summary.get_summary(db, user, session_id)


@router.post(
    "/{session_id}/summary/retry",
    response_model=SessionSummary,
    operation_id="retrySessionSummary",
    responses=error_responses(403, 404, 503),
)
async def retry_session_summary(
    request: Request, session_id: uuid.UUID, db: DbSession, user: CurrentUser
) -> SessionSummary:
    """Try again after the summary failed. A no-op otherwise."""
    settings = request.app.state.settings
    return await session_summary.retry_summary(db, user, session_id, max_attempts=settings.job_max_attempts)


@router.get(
    "/{session_id}/export",
    response_model=SessionExport,
    operation_id="exportSession",
    responses=error_responses(404, 503),
)
async def export_session(
    request: Request, response: Response, session_id: uuid.UUID, db: DbSession, user: CurrentUser
) -> SessionExport:
    """Download the session as JSON: turns, every transcript revision, AI replies, every analysis
    run with its provenance, and summaries (M8; FR-102, AT-15). Audio is not included."""
    dictionary: DictionaryProvider = request.app.state.providers.dictionary
    data = await export.export_session(db, user, session_id, dictionary)
    stamp = data.session.created_at.strftime("%Y%m%d-%H%M")
    response.headers["Content-Disposition"] = (
        f'attachment; filename="hanashi-session-{stamp}-{str(data.session.id)[:8]}.json"'
    )
    return data
