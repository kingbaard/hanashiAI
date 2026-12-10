"""A session's scene as the browser sees it (ADR 009)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.domain.happenings import NarrationKind
from app.domain.scenes import Stage, WrapUpReason


class MenuItemOut(BaseModel):
    id: str
    name: str
    reading: str
    price: int = Field(description="Yen, tax included.")
    category: Literal["main", "side", "drink", "dessert"]


class OrderLineOut(BaseModel):
    item_id: str
    name: str
    quantity: int
    line_total: int


class RestaurantSceneOut(BaseModel):
    shop_name: str
    shop_reading: str
    shop_type: str
    menu: list[MenuItemOut]
    order: list[OrderLineOut]
    total: int = Field(description="Computed by the server from menu prices.")
    stage: Stage


class WrapUpOut(BaseModel):
    reason: WrapUpReason
    after_turn_id: uuid.UUID = Field(
        description="The AI reply after which the partner wrapped up. Offer to end the session only "
        "while this is still the last turn."
    )


class NarrationOut(BaseModel):
    """Something the scene manager made happen (ADR 014)."""

    kind: NarrationKind = Field(
        description="character: what the partner's character did; event: something from outside."
    )
    text: str = Field(description="One Japanese sentence. Shown, not spoken.")
    after_turn_id: uuid.UUID = Field(description="The AI reply it followed.")


class SceneManagerInfo(BaseModel):
    provider: str
    model_id: str
    prompt_version: str | None
    is_fixture: bool = Field(description="The fake scene manager: fixed rules, not a language model.")


class ObjectiveOut(BaseModel):
    id: str
    text: str
    met: bool
    met_turn_id: uuid.UUID | None = Field(
        description="The AI reply after which the scene manager judged the objective reached."
    )


class SessionObjectives(BaseModel):
    """Objectives the learner asked for (ADR 011). Only the learner sees them; the partner is
    not told."""

    state: Literal["pending", "ready"] = Field(description="pending: still being written.")
    source: Literal["model", "template"] | None = Field(
        description="model: written for this session by ``generator``; template: fixed fallback "
        "objectives (generation failed)."
    )
    items: list[ObjectiveOut]
    generator: SceneManagerInfo | None


class SessionScene(BaseModel):
    """The latest version of the scene. ``version`` is null when the session has no scene record
    yet (a scenario without a setting before its first reply)."""

    session_id: uuid.UUID
    version: int | None
    source_turn_id: uuid.UUID | None = Field(
        description="The AI reply this version was recorded after; null for the starting scene."
    )
    restaurant: RestaurantSceneOut | None
    wrap_up: WrapUpOut | None
    narrations: list[NarrationOut] = Field(description="In order; at most one per AI reply.")
    manager: SceneManagerInfo | None
    updated_at: datetime | None
    objectives: SessionObjectives | None = Field(
        default=None, description="Null unless the learner asked for objectives (ADR 011)."
    )
