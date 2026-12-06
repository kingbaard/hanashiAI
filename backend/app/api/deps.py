"""Request dependencies: database session, current user, trusted-origin check."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.services.errors import DomainError
from app.services.users import get_demo_user

MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


class OriginNotAllowed(DomainError):
    code = "origin_not_allowed"
    status_code = 403


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    async with request.app.state.sessionmaker() as session:
        yield session


DbSession = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(db: DbSession) -> User:
    """ADR 002: there is no authentication; every request acts as the demo user.

    This is the single place to replace when authentication is re-enabled.
    """
    return await get_demo_user(db)


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_trusted_origin(request: Request) -> None:
    """Reject mutating requests not sent by the app's own pages.

    Browsers attach ``Origin`` to cross-site and same-origin POST/PATCH/DELETE
    requests made with fetch. Requests without it (e.g. curl) must set it explicitly.
    """
    if request.method not in MUTATING_METHODS:
        return
    origin = (request.headers.get("origin") or "").rstrip("/")
    if origin not in request.app.state.settings.allowed_origin_set:
        raise OriginNotAllowed("request origin is not allowed")
