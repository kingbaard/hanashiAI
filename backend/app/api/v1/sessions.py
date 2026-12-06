from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import CurrentUser, DbSession
from app.api.errors import error_responses
from app.schemas.sessions import Session, SessionCreate, SessionList
from app.services import sessions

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
