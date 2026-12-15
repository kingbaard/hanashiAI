"""Current user and profile (ADR 002: always the single seeded demo user)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Profile, User
from app.schemas.me import DisplayPreferences, Me, Preferences, PreferencesUpdate
from app.services.errors import NotFound, NotReady


async def get_demo_user(db: AsyncSession) -> User:
    user = await db.scalar(select(User).where(User.is_demo.is_(True)))
    if user is None:
        raise NotReady("demo user is missing; run database migrations")
    return user


async def _get_profile(db: AsyncSession, user: User, *, for_update: bool = False) -> Profile:
    stmt = select(Profile).where(Profile.user_id == user.id)
    if for_update:
        stmt = stmt.with_for_update()
    profile = await db.scalar(stmt)
    if profile is None:
        raise NotFound("profile not found")
    return profile


def _to_me(user: User, profile: Profile) -> Me:
    return Me(
        id=user.id,
        is_demo=user.is_demo,
        preferences=Preferences(
            explanation_language=profile.explanation_language,
            skill_level=profile.skill_level,
            display=DisplayPreferences.model_validate(profile.display_preferences),
            partner_thinks=profile.partner_thinks,
        ),
    )


async def get_me(db: AsyncSession, user: User) -> Me:
    return _to_me(user, await _get_profile(db, user))


async def get_skill_level(db: AsyncSession, user: User) -> str:
    return (await _get_profile(db, user)).skill_level


async def update_preferences(db: AsyncSession, user: User, update: PreferencesUpdate) -> Me:
    profile = await _get_profile(db, user, for_update=True)
    if update.explanation_language is not None:
        profile.explanation_language = update.explanation_language
    if update.skill_level is not None:
        profile.skill_level = update.skill_level
    if update.display is not None:
        profile.display_preferences = update.display.model_dump()
    if update.partner_thinks is not None:
        profile.partner_thinks = update.partner_thinks
    await db.commit()
    await db.refresh(profile)
    return _to_me(user, profile)
