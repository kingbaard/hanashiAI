"""Conversation sessions (FR-003, FR-004) and the scenario catalog."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from app.domain.catalog import SCENARIOS_BY_ID, RegisterId, SkillLevel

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


# BaseModel defines a ``register`` attribute, so the field is ``register_`` in Python
# and ``register`` in JSON.
_ALIASED = ConfigDict(populate_by_name=True, serialize_by_alias=True)


class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", **_ALIASED)

    scenario: str
    # Defaults to the scenario's first allowed register.
    register_: RegisterId | SkipJsonSchema[None] = Field(default=None, alias="register")

    @model_validator(mode="after")
    def _check_catalog(self) -> SessionCreate:
        scenario = SCENARIOS_BY_ID.get(self.scenario)
        if scenario is None:
            raise ValueError(f"unknown scenario {self.scenario!r}")
        if self.register_ is not None and self.register_ not in scenario.registers:
            raise ValueError(f"register {self.register_!r} is not offered for scenario {self.scenario!r}")
        return self


class Session(BaseModel):
    model_config = _ALIASED

    id: uuid.UUID
    scenario: str
    register_: RegisterId = Field(alias="register")
    skill_level: SkillLevel
    status: SessionStatus
    turn_count: int
    created_at: datetime
    updated_at: datetime
    ended_at: datetime | None


class SessionList(BaseModel):
    items: list[Session]
