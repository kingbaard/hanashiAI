"""Choosing the partner's voice before a session begins (ADR 019)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class VoiceOut(BaseModel):
    id: str
    name: str
    description: str
    gender: Literal["female", "male"] = Field(description="How the voice sounds.")
    credit: str = Field(description="Attribution required by the voice's terms; display it.")
    sample_url: str


class FriendVoice(BaseModel):
    """The second partner's voice in a group scene (ADR 048)."""

    name: str = Field(description="The second partner's name.")
    suggested: str = Field(description="Matched to them, unlike the partner's suggested voice.")
    chosen: str | None = Field(description="The voice the learner chose for them; null until then.")


class SessionVoices(BaseModel):
    """The voices on offer. ``suggested`` fits the partner; null while it is being chosen."""

    state: Literal["pending", "ready"]
    suggested: str | None
    chosen: str | None = Field(description="The voice the learner confirmed; null until then.")
    items: list[VoiceOut]
    friend: FriendVoice | None = Field(
        default=None, description="In a group scene (ADR 048): the second partner's voice; else null."
    )


class VoiceChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voice: str = Field(max_length=64)
    friend_voice: str | None = Field(
        default=None,
        max_length=64,
        description="In a group scene (ADR 048): the second partner's voice; null keeps the match.",
    )
