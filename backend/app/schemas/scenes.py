"""A session's scene as the browser sees it (ADR 009)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.domain.happenings import NarrationKind
from app.domain.personas import Relationship
from app.domain.scenes import Feeling, Stage, WrapUpReason
from app.schemas.dictionary import Ruby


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
        description="character: what the partner's character did; event: something from outside; "
        "move: the learner chose to go somewhere (ADR 023)."
    )
    text: str = Field(description="One Japanese sentence. Shown, not spoken.")
    ruby: list[Ruby] = Field(description="Furigana for ``text``; the texts join to it.")
    after_turn_id: uuid.UUID = Field(description="The AI reply it followed.")
    en: str | None = Field(
        default=None, description="The same line in English, if the scene manager gave one (ADR 025)."
    )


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


class PlaceOut(BaseModel):
    ja: str
    en: str
    ruby: list[Ruby] = Field(description="Furigana for ``ja``; the texts join to it.")


class SettingOut(BaseModel):
    """Where the characters are (ADR 022), as last recorded by the scene manager."""

    together: bool
    learner: PlaceOut | None = Field(description="Null if not known.")
    partner: PlaceOut | None = Field(description="Null if not known.")


class MoveOfferOut(BaseModel):
    """The two might be about to go somewhere (ADR 023): ask the learner whether to."""

    place: PlaceOut
    after_turn_id: uuid.UUID = Field(description="The AI reply it followed; names the offer.")


class SceneDirection(BaseModel):
    """The learner's /scene wish (ADR 029)."""

    model_config = ConfigDict(extra="forbid")

    wish: str = Field(min_length=1, max_length=200, description="What should happen, in any language.")


class SceneActResult(BaseModel):
    """What came of the learner's /do (ADR 034), and the partner's reaction if they chose to
    speak at once."""

    scene: SessionScene
    reaction_turn_id: uuid.UUID | None = Field(
        description="The partner's own line about it, spoken next; null if they wait for the learner."
    )


class SceneAction(BaseModel):
    """Something the learner does (/do, ADR 034); the scene manager says how it turns out."""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(
        min_length=1,
        max_length=200,
        description="What the learner does, in any language, e.g. I flip a coin.",
    )


class MoveAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    after_turn_id: uuid.UUID = Field(description="``move_offer.after_turn_id``.")
    go: bool = Field(description="false: stay where you are.")


class PartnerOut(BaseModel):
    """What the learner knows about the AI partner (ADR 012)."""

    relationship: Relationship = Field(
        description="friend and colleague: the learner knows the name from the start; stranger: "
        "only once the partner has said it."
    )
    name: str | None = Field(description="Null while the learner does not know it.")
    reading: str | None = Field(description="The name in hiragana; null with ``name``.")
    about: str = Field(description="Short, in English: what they do, or who they seem to be.")


class PartnerFeelingOut(BaseModel):
    """How the partner feels after a reply, judged by the scene manager for the robot's face
    (ADR 030). A guess from the words, not a measurement."""

    feeling: Feeling
    after_turn_id: uuid.UUID


class GrammarGoalOut(BaseModel):
    """A grammar point the learner chose to use in this session (ADR 035)."""

    point_id: str
    label: str
    label_ja: str
    example: str
    example_en: str
    met_turn_id: uuid.UUID | None = Field(
        description=(
            "The learner turn whose current text first uses it, found by the rule-based "
            "detector; null if not yet."
        )
    )


class SessionScene(BaseModel):
    """The latest version of the scene. ``version`` is null when the session has no scene record
    yet (sessions from before ADR 022, until their first reply)."""

    session_id: uuid.UUID
    partner: PartnerOut
    companion: PartnerOut | None = Field(
        default=None,
        description="The second partner in a group scene (ADR 027, 048), known by name from the start; "
        "null in a scene with one partner.",
    )
    version: int | None
    source_turn_id: uuid.UUID | None = Field(
        description="The AI reply this version was recorded after; null for the starting scene."
    )
    restaurant: RestaurantSceneOut | None
    setting: SettingOut | None = Field(
        description="Null while it is being read from the learner's own scene, or if it is not known."
    )
    move_offer: MoveOfferOut | None = Field(description="Null once answered or no longer current.")
    wrap_up: WrapUpOut | None
    narrations: list[NarrationOut] = Field(
        description=(
            "In order; at most one from the scene manager per AI reply, plus the learner's "
            "directions (ADR 029)."
        )
    )
    manager: SceneManagerInfo | None
    updated_at: datetime | None
    objectives: SessionObjectives | None = Field(
        default=None, description="Null unless the learner asked for objectives (ADR 011)."
    )
    feeling: PartnerFeelingOut | None = Field(
        default=None, description="Null until the manager has judged a reply (ADR 030)."
    )
    grammar_goals: list[GrammarGoalOut] = Field(
        default_factory=list, description="The grammar points the learner chose for this session (ADR 035)."
    )
