"""What the learner asked for before a session: the situation, the partner (ADR 017) and who the
learner is (ADR 026).

Free text written by the learner. It describes fiction for the models to play; prompts pass it as
a quoted description that cannot change their rules.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_DESCRIPTION_CHARS = 300
# The situation and the partner may be longer (2026-12-15): 1,000 characters each still fits the
# largest prompt that includes them (reply feedback) in an 8,192-token context.
MAX_SCENE_CHARS = 1000
MAX_NAME_CHARS = 20


class SessionSetup(BaseModel):
    """The learner's own scene. Anything left out is chosen by the app."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    situation: str | None = Field(
        default=None, max_length=MAX_SCENE_CHARS, description="What is going on, in any language."
    )
    partner: str | None = Field(
        default=None,
        max_length=MAX_SCENE_CHARS,
        description="Who the partner is and what they are like, in any language.",
    )
    partner_name: str | None = Field(default=None, max_length=MAX_NAME_CHARS)
    acquainted: bool | None = Field(
        default=None,
        description="Whether the two already know each other; null: decided by scenario and register.",
    )

    learner_name: str | None = Field(
        default=None, max_length=MAX_NAME_CHARS, description="What the partner calls the learner (ADR 026)."
    )
    learner: str | None = Field(
        default=None,
        max_length=MAX_DESCRIPTION_CHARS,
        description="Who the learner is in this conversation (job, where from, ...), in any language.",
    )

    story: str | None = Field(
        default=None,
        max_length=MAX_DESCRIPTION_CHARS,
        description="What the learner wants to tell a story about (ADR 036), in any language.",
    )

    group: bool | None = Field(
        default=None,
        description="Experimental: the learner's friend joins the conversation (ADR 027).",
    )
    friend: str | None = Field(
        default=None,
        max_length=MAX_SCENE_CHARS,
        description="Who the second partner is and what they are like, in any language (ADR 048). "
        "Implies ``group``; null: someone the app chooses.",
    )
    friend_name: str | None = Field(
        default=None, max_length=MAX_NAME_CHARS, description="The second partner's name (ADR 048)."
    )

    @field_validator(
        "situation", "partner", "partner_name", "learner_name", "learner", "story", "friend", "friend_name"
    )
    @classmethod
    def _one_line(cls, value: str | None) -> str | None:
        """One line without control characters or double quotes (the prompts' delimiter)."""
        if value is None:
            return None
        printable = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in value)
        return re.sub(r"\s+", " ", printable.replace('"', "'")).strip() or None

    @property
    def empty(self) -> bool:
        return self == SessionSetup()

    @property
    def with_friend(self) -> bool:
        """A second partner joins (ADR 027): asked for, or described (ADR 048)."""
        return bool(self.group or self.friend or self.friend_name)


def load_setup(raw: dict[str, Any] | None) -> SessionSetup | None:
    """A session's stored setup."""
    return SessionSetup.model_validate(raw) if raw else None


def about_learner(setup: SessionSetup | None) -> str | None:
    """The learner's name and description in one line, for the feedback (ADR 026)."""
    if setup is None:
        return None
    parts = [f"name: {setup.learner_name}" if setup.learner_name else None, setup.learner]
    return "; ".join(p for p in parts if p) or None
