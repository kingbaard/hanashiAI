"""Ideas for what can happen in a scene (ADR 014).

Product content, like the scenario catalog. The scene manager fits one idea to the moment and
writes the line; without an idea, the local model narrated thunder nearly every time. Each session
deals its scenario's ideas in its own order, so nothing repeats until they are used up. Written by
an AI assistant; not reviewed by a native speaker.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from typing import Literal

# move: the learner chose to go somewhere (ADR 023); never an idea.
NarrationKind = Literal["character", "event", "move"]
NARRATION_KINDS: tuple[NarrationKind, ...] = ("character", "event")


@dataclass(frozen=True)
class Idea:
    kind: NarrationKind
    text: str


def _ideas(character: tuple[str, ...], event: tuple[str, ...]) -> tuple[Idea, ...]:
    return (*(Idea("character", t) for t in character), *(Idea("event", t) for t in event))


IDEAS: dict[str, tuple[Idea, ...]] = {
    "free_conversation": _ideas(
        (
            "the partner's phone rings",
            "the partner's stomach growls loudly",
            "the partner sneezes several times",
            "the partner takes out a snack",
            "the partner spills a little of their drink",
            "the partner shows a photo on their phone",
        ),
        (
            "it starts to rain",
            "a cat walks up",
            "a festival drum is heard from outside",
            "a strong wind blows",
            "a street vendor's sweet potato truck passes",
            "a dog barks nearby",
        ),
    ),
    "restaurant": _ideas(
        (
            "the staff member drops a spoon",
            "the staff member hurries to answer the shop's phone",
            "the staff member puts up a poster for a new dish",
            "the staff member nearly trips",
            "the staff member turns up the fan because it is hot",
            "the staff member wipes the fogged-up window",
        ),
        (
            "it starts to rain outside",
            "a group of noisy students comes in",
            "a good smell comes from the kitchen",
            "the lights go out for a moment",
            "a cat looks in from the doorway",
            "a baseball game on the shop's TV gets exciting",
        ),
    ),
    "travel": _ideas(
        (
            "the partner opens a big map",
            "the partner's hat is blown off by the wind",
            "the partner's phone rings",
            "the partner takes out an umbrella",
            "the partner notices a famous building in the distance",
        ),
        (
            "it starts to rain",
            "a station announcement says a train is late",
            "a tour group passes by",
            "a pigeon comes close",
            "street musicians start to play",
            "a police car passes with its siren on",
        ),
    ),
    "work_school": _ideas(
        (
            "the partner's computer freezes",
            "the partner drops a pile of papers",
            "the partner's phone rings",
            "the partner takes out sweets brought back from a trip",
            "the partner yawns widely",
        ),
        (
            "the printer makes a strange noise",
            "a chime sounds in the building",
            "it starts to rain outside",
            "someone knocks on the door",
            "the air conditioner stops",
            "a delivery arrives",
        ),
    ),
}


def next_idea(scenario: str, session_id: uuid.UUID, happened: int) -> Idea:
    """The idea for a session's next line, after ``happened`` lines."""
    ideas = list(IDEAS.get(scenario) or IDEAS["free_conversation"])
    random.Random(session_id.int).shuffle(ideas)  # noqa: S311 - variety, not security
    return ideas[happened % len(ideas)]
