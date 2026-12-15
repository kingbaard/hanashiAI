from __future__ import annotations

from fastapi import APIRouter, Request

from app.domain.catalog import SCENARIOS
from app.domain.story_prompts import STORY_PROMPTS
from app.domain.styles import STYLES
from app.schemas.sessions import (
    ScenarioList,
    ScenarioOut,
    SpeakingStyleList,
    SpeakingStyleOut,
    StoryPromptList,
    StoryPromptOut,
)
from app.services.sessions import style_available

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


@router.get("/story-prompts", response_model=StoryPromptList, operation_id="listStoryPrompts")
async def list_story_prompts() -> StoryPromptList:
    """Ideas for a story (ADR 036), for a learner who cannot think of one; the browser picks one
    at random."""
    return StoryPromptList(items=[StoryPromptOut(en=p.en, ja=p.ja) for p in STORY_PROMPTS])


@router.get("/speaking-styles", response_model=SpeakingStyleList, operation_id="listSpeakingStyles")
async def list_speaking_styles(request: Request) -> SpeakingStyleList:
    """Speaking styles of the AI partner (ADR 007), each with whether this server has its adapter
    configured. Unavailable styles are listed so the learner can see what exists."""
    style_models = request.app.state.settings.conversation_style_models
    items = []
    for style in STYLES:
        available = style_available(style.id, style_models)
        items.append(
            SpeakingStyleOut(
                id=style.id,
                title=style.title,
                title_ja=style.title_ja,
                description=style.description,
                registers=list(style.registers),
                available=available,
                unavailable_reason=None if available else "adapter_not_configured",
            )
        )
    return SpeakingStyleList(items=items)
