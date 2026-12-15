"""Conversation scenario catalog (PRD §2.1, FR-003).

Product content, not provider configuration. Scenario IDs are stored on sessions,
so existing IDs must not be renamed; add new ones instead.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

RegisterId = Literal["casual", "polite", "formal"]
SkillLevel = Literal["beginner", "intermediate", "advanced"]
ExplanationLanguage = Literal["en", "ja"]


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    title_ja: str
    goal: str
    registers: tuple[RegisterId, ...]
    # Outside events and partner actions in the scene (ADR 014, 024); off where they would
    # interrupt the learner, as in storytelling (ADR 036).
    events: bool = True

    @property
    def default_register(self) -> RegisterId:
        return self.registers[0]


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(
        "free_conversation",
        "Free conversation",
        "フリートーク",
        "Chat about daily activities or interests",
        ("casual", "polite"),
    ),
    Scenario("restaurant", "Restaurant roleplay", "レストラン", "Order, ask questions, pay", ("polite",)),
    Scenario("travel", "Travel interaction", "旅行", "Ask for directions or explain plans", ("polite",)),
    Scenario(
        "work_school",
        "Work / school exchange",
        "職場・学校",
        "Explain tasks and ask clarifying questions",
        ("polite", "formal"),
    ),
    Scenario(
        "storytelling",
        "Tell a story",
        "ストーリー",
        "Tell a story; your partner listens and asks what happened",
        ("casual", "polite"),
        events=False,
    ),
)

SCENARIOS_BY_ID: dict[str, Scenario] = {s.id: s for s in SCENARIOS}
