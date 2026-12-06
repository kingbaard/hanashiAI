from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, DbSession
from app.api.errors import error_responses
from app.schemas.me import Me, PreferencesUpdate
from app.services import users

router = APIRouter(tags=["me"])


@router.get("/me", response_model=Me, operation_id="getMe", responses=error_responses(503))
async def get_me(db: DbSession, user: CurrentUser) -> Me:
    """The current user. With no authentication (ADR 002) this is always the demo user."""
    return await users.get_me(db, user)


@router.patch(
    "/me/preferences",
    response_model=Me,
    operation_id="updatePreferences",
    responses=error_responses(403, 503),
)
async def update_preferences(body: PreferencesUpdate, db: DbSession, user: CurrentUser) -> Me:
    """Partially update profile preferences. Applies to sessions started afterwards."""
    return await users.update_preferences(db, user, body)
