from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.deps import CurrentUser, DbSession
from app.api.errors import error_responses
from app.providers.protocols import DictionaryProvider
from app.schemas.insights import SessionAnalyses, SessionGrammar, SessionVocabulary
from app.schemas.sessions import Session, SessionCreate, SessionList
from app.services import session_insights, sessions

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
async def create_session(body: SessionCreate, db: DbSession, user: CurrentUser) -> Session:
    """Start a session. Skill level is copied from the profile at creation time."""
    return await sessions.create_session(db, user, body)


@router.get(
    "/{session_id}", response_model=Session, operation_id="getSession", responses=error_responses(404, 503)
)
async def get_session(session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> Session:
    return await sessions.get_session(db, user, session_id)


def _lifecycle(action: sessions.Action, summary: str) -> None:
    async def handler(session_id: uuid.UUID, db: DbSession, user: CurrentUser) -> Session:
        return await sessions.transition(db, user, session_id, action)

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
