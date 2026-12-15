"""Conversation sessions (FR-003, FR-004) and the scenario catalog."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from app.domain.catalog import SCENARIOS_BY_ID, RegisterId, SkillLevel
from app.domain.setup import SessionSetup
from app.domain.styles import STANDARD, STYLES_BY_ID, StyleId

SessionStatus = Literal["active", "paused", "ended"]


class ScenarioOut(BaseModel):
    id: str
    title: str
    title_ja: str
    goal: str
    registers: list[RegisterId]
    default_register: RegisterId


class ScenarioList(BaseModel):
    items: list[ScenarioOut]


class StoryPromptOut(BaseModel):
    en: str
    ja: str


class StoryPromptList(BaseModel):
    """Ideas for a story when the learner cannot think of one (ADR 036)."""

    items: list[StoryPromptOut]


class SpeakingStyleOut(BaseModel):
    """A speaking style of the AI partner (ADR 007). ``available`` is false when the deployment
    has no adapter model configured for it; such a style cannot be chosen."""

    id: StyleId
    title: str
    title_ja: str
    description: str
    registers: list[RegisterId]
    available: bool
    unavailable_reason: Literal["adapter_not_configured"] | None


class SpeakingStyleList(BaseModel):
    items: list[SpeakingStyleOut]


def style_registers(scenario_id: str, style_id: str) -> tuple[RegisterId, ...]:
    """Registers offered by both the scenario and the style, in the scenario's order."""
    scenario, style = SCENARIOS_BY_ID[scenario_id], STYLES_BY_ID[style_id]
    return tuple(r for r in scenario.registers if r in style.registers)


# BaseModel defines a ``register`` attribute, so the field is ``register_`` in Python
# and ``register`` in JSON.
_ALIASED = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", **_ALIASED)

    scenario: str
    # Defaults to the first register offered by both the scenario and the speaking style.
    register_: RegisterId | SkipJsonSchema[None] = Field(default=None, alias="register")
    speaking_style: StyleId = STANDARD
    # ADR 011: HanashiAI writes a few objectives for this session and ticks them off as they are
    # reached. The session starts at once; the objectives follow within seconds.
    objectives: bool = False
    first_speaker: Literal["learner", "partner"] = Field(
        default="learner",
        description="With `partner`, the first turn is the partner's, written in the background (ADR 018).",
    )
    setup: SessionSetup | None = Field(
        default=None, description="The learner's own situation and partner (ADR 017)."
    )
    grammar_goals: list[str] = Field(
        default_factory=list,
        max_length=2,
        description=(
            "Up to two grammar catalogue point IDs to use in this session (ADR 035); only "
            "points the detector can check."
        ),
    )

    @model_validator(mode="after")
    def _check_catalog(self) -> SessionCreate:
        scenario = SCENARIOS_BY_ID.get(self.scenario)
        if scenario is None:
            raise ValueError(f"unknown scenario {self.scenario!r}")
        if self.register_ is not None and self.register_ not in scenario.registers:
            raise ValueError(f"register {self.register_!r} is not offered for scenario {self.scenario!r}")
        shared = style_registers(self.scenario, self.speaking_style)
        if not shared:
            raise ValueError(
                f"speaking style {self.speaking_style!r} does not fit scenario {self.scenario!r}"
            )
        if self.register_ is not None and self.register_ not in shared:
            raise ValueError(
                f"register {self.register_!r} is not offered for speaking style {self.speaking_style!r}"
            )
        if self.speaking_style == "close_friend" and self.setup and self.setup.acquainted is False:
            raise ValueError("close friends already know each other")
        return self


class SessionTitle(BaseModel):
    """AI-written title for the session list (not feedback). Shown in place of the scenario
    title once it exists; refreshed after ten turns, and at the end if the conversation grew since."""

    text: str
    provider: str
    model_id: str
    prompt_version: str | None
    is_fixture: bool
    generated_at: datetime
    source_turns: int = Field(
        description="Turns (learner and AI) the title was made from, at most 30; a session-end "
        "refresh happens only if the conversation has more."
    )


class SessionPlace(BaseModel):
    """Where the partner was at the latest scene version (ADR 022), for the session's picture."""

    ja: str
    en: str


class Session(BaseModel):
    model_config = _ALIASED

    id: uuid.UUID
    scenario: str
    register_: RegisterId = Field(alias="register")
    skill_level: SkillLevel
    speaking_style: StyleId
    title: SessionTitle | None
    setup: SessionSetup | None = Field(description="Null when the app chose the scene (ADR 017).")
    choosing_voice: bool = Field(
        description="The partner's voice is yet to be confirmed, before the conversation begins (ADR 019)."
    )
    grammar_goals: list[str] = Field(
        description="Grammar catalogue point IDs chosen for this session (ADR 035)."
    )
    status: SessionStatus
    turn_count: int
    place: SessionPlace | None = Field(
        default=None, description="Where the partner is (or last was), once known (ADR 022)."
    )
    created_at: datetime
    updated_at: datetime
    ended_at: datetime | None


class SessionList(BaseModel):
    items: list[Session]
