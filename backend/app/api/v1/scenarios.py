from __future__ import annotations

from fastapi import APIRouter

from app.domain.catalog import SCENARIOS
from app.schemas.sessions import ScenarioList, ScenarioOut

router = APIRouter(tags=["sessions"])


@router.get("/scenarios", response_model=ScenarioList, operation_id="listScenarios")
async def list_scenarios() -> ScenarioList:
    """Conversation scenarios and the registers each one offers (PRD §2.1)."""
    return ScenarioList(
        items=[
            ScenarioOut(
                id=s.id,
                title=s.title,
                title_ja=s.title_ja,
                goal=s.goal,
                registers=list(s.registers),
                default_register=s.default_register,
            )
            for s in SCENARIOS
        ]
    )
