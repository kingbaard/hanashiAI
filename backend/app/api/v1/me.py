from __future__ import annotations

from fastapi import APIRouter, Request

from app.api.deps import CurrentUser, DbSession
from app.api.errors import error_responses
from app.schemas.me import Me, PreferencesUpdate
from app.services import users

router = APIRouter(tags=["me"])


@router.get("/me", response_model=Me, operation_id="getMe", responses=error_responses(503))
async def get_me(request: Request, db: DbSession, user: CurrentUser) -> Me:
    """The current user. With no authentication (ADR 002) this is always the demo user."""
    return _with_capabilities(request, await users.get_me(db, user))


def _with_capabilities(request: Request, me: Me) -> Me:
    thinking = request.app.state.settings.conversation_thinking_effort is not None
    return me.model_copy(update={"partner_thinking_available": thinking})


@router.patch(
    "/me/preferences",
    response_model=Me,
    operation_id="updatePreferences",
    responses=error_responses(403, 503),
)
async def update_preferences(
    body: PreferencesUpdate, request: Request, db: DbSession, user: CurrentUser
) -> Me:
    """Partially update profile preferences. Applies to sessions started afterwards, except
    ``partner_thinks``, which applies from the next reply."""
    return _with_capabilities(request, await users.update_preferences(db, user, body))
