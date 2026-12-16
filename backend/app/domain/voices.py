"""Matching a synthetic voice to the session's partner (ADR 019).

Which voices exist depends on the TTS provider (``ProviderSet.tts_voices``). The app's own partners
have a known gender and age, so a rule picks their voice; a partner the learner described is
matched by a model (``app.prompts.voice_casting``).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

Gender = Literal["female", "male"]
Age = Literal["teen", "young", "adult", "older"]
_AGES: tuple[Age, ...] = ("teen", "young", "adult", "older")


class Voice(BaseModel):
    """One voice of the TTS provider. ``id`` is what its adapter takes as ``voice``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    name: str
    description: str  # shown to the learner and to the casting model
    gender: Gender  # how the voice sounds
    age: Age
    credit: str  # attribution its terms require


class VoiceCasting(BaseModel):
    """The voice proposed for a session's partner, with its provenance."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    state: Literal["pending", "ready"]
    voice: str | None = None
    source: Literal["rule", "model", "default"] | None = None
    provider: str | None = None
    model_id: str | None = None
    prompt_version: str | None = None


def match_voice(voices: Sequence[Voice], *, gender: Gender | None, age: Age | None, seed: int) -> Voice:
    """The closest voice: gender first, then age. ``seed`` decides between equally close ones, so
    partners of the same kind do not all sound alike."""

    def distance(voice: Voice) -> int:
        years = abs(_AGES.index(voice.age) - _AGES.index(age)) if age else 0
        return years + (len(_AGES) if gender and voice.gender != gender else 0)

    best = min(distance(v) for v in voices)
    closest = [v for v in voices if distance(v) == best]
    return closest[seed % len(closest)]


def friend_voice(
    voices: Sequence[Voice],
    partner_voice: str,
    chosen: str | None,
    *,
    gender: Gender | None,
    age: Age | None,
    seed: int,
) -> str:
    """The second partner's voice in a group scene (ADR 027, 048): the one the learner chose, if
    still offered; else matched to them among the voices other than the partner's."""
    if chosen and any(v.id == chosen for v in voices):
        return chosen
    others = [v for v in voices if v.id != partner_voice]
    return match_voice(others, gender=gender, age=age, seed=seed).id if others else partner_voice


def usable_voice(voices: Sequence[Voice], chosen: str | None, default: str) -> str:
    """The session's voice, unless the TTS provider no longer offers it."""
    return chosen if chosen and any(v.id == chosen for v in voices) else default
