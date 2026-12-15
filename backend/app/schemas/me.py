"""Current user and profile preferences (FR-002; single demo user per ADR 002)."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, model_validator
from pydantic.json_schema import SkipJsonSchema

from app.domain.catalog import ExplanationLanguage, SkillLevel


class DisplayPreferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    furigana: bool = True


class Preferences(BaseModel):
    explanation_language: ExplanationLanguage
    skill_level: SkillLevel
    display: DisplayPreferences
    # The partner thinks before replying: slower, maybe better replies (ADR 038). From the next reply.
    partner_thinks: bool = False


class Me(BaseModel):
    id: uuid.UUID
    is_demo: bool
    preferences: Preferences
    # Whether the conversation model is set up to think on request (ADR 038); if not,
    # ``partner_thinks`` has no effect.
    partner_thinking_available: bool = False


class PreferencesUpdate(BaseModel):
    """Partial update: omitted fields are unchanged."""

    model_config = ConfigDict(extra="forbid")

    # ``SkipJsonSchema[None]``: fields may be omitted but not sent as null.
    explanation_language: ExplanationLanguage | SkipJsonSchema[None] = None
    skill_level: SkillLevel | SkipJsonSchema[None] = None
    display: DisplayPreferences | SkipJsonSchema[None] = None
    partner_thinks: bool | SkipJsonSchema[None] = None

    @model_validator(mode="after")
    def _not_empty(self) -> PreferencesUpdate:
        if not self.model_fields_set:
            raise ValueError("at least one preference must be provided")
        for name in self.model_fields_set:
            if getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self
