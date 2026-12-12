"""Versioned public API. Mutations require a trusted Origin (ADR 002)."""

from fastapi import APIRouter, Depends

from app.api.deps import require_trusted_origin
from app.api.v1 import dictionary, me, scenarios, sessions, study, turns, voices

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_trusted_origin)])
router.include_router(me.router)
router.include_router(scenarios.router)
router.include_router(sessions.router)
router.include_router(turns.router)
router.include_router(dictionary.router)
router.include_router(voices.router)
router.include_router(study.router)
router.include_router(study.sessions_router)
