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


class SessionVoices(BaseModel):
    """The voices on offer. ``suggested`` fits the partner; null while it is being chosen."""

    state: Literal["pending", "ready"]
    suggested: str | None
    chosen: str | None = Field(description="The voice the learner confirmed; null until then.")
    items: list[VoiceOut]


class VoiceChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    voice: str = Field(max_length=64)
