"""Ideas for outside events in a scene (ADR 014).

Product content, like the scenario catalog. An idea tied to a time of day says so in brackets, so
the manager can see it does not fit another hour. The scene manager fits one idea to the moment and
writes the line; without an idea, the local model narrated thunder nearly every time. Each session
deals its scenario's ideas in its own order, so nothing repeats until they are used up. What the
partner does is not dealt: it comes from what they just said (ADR 024). Written by an AI
assistant; not reviewed by a native speaker.
"""

from __future__ import annotations

import random
import uuid
from typing import Literal

# character: what the partner does (ADR 024); event: something from outside, from the ideas below;
# move: the learner chose to go somewhere (ADR 023); direction: the learner asked for it (/scene, ADR 029).
NarrationKind = Literal["character", "event", "move", "direction"]

IDEAS: dict[str, tuple[str, ...]] = {
    "free_conversation": (
        "it starts to rain",
        "a cat walks up",
        "a festival drum is heard from outside",
        "a strong wind blows",
        "a street vendor's sweet potato truck passes",
        "a dog barks nearby",
        "the sun comes out from behind the clouds (daytime only)",
        "children run past laughing",
        "somebody starts to play the guitar",
        "a helicopter flies over",
        "a bicycle bell rings close by",
        "a good smell comes from a bakery",
        "a balloon drifts past in the wind",
        "somebody's phone rings loudly",
        "a big truck passes with a lot of noise",
        "an ambulance siren comes closer and passes",
    ),
    "restaurant": (
        "it starts to rain outside",
        "a group of noisy students comes in",
        "a good smell comes from the kitchen",
        "the lights go out for a moment",
        "a cat looks in from the doorway",
        "a baseball game on the shop's TV gets exciting",
        "something falls with a loud noise in the kitchen",
        "a queue forms outside the door",
        "a regular customer greets everyone loudly",
        "the shop's telephone rings",
        "a baby at another table starts to cry",
        "an old popular song starts on the radio",
        "a delivery of vegetables arrives",
        "people at another table sing a birthday song",
        "steam rises from the kitchen",
        "the door is blown open by the wind",
    ),
    "travel": (
        "it starts to rain",
        "a station announcement says a train is late",
        "a tour group passes by",
        "a pigeon comes close",
        "street musicians start to play",
        "a police car passes with its siren on",
        "a person in a mascot costume walks past",
        "a shop starts handing out free samples",
        "the clock tower chimes",
        "school children on a trip walk past in a line (daytime only)",
        "a strong wind blows somebody's hat away",
        "a taxi stops right in front",
        "a festival procession goes by",
        "the sun comes out and it gets hot (daytime only)",
        "somebody drops a suitcase with a loud noise",
        "a bus arrives full of people",
    ),
    "work_school": (
        "the printer makes a strange noise",
        "a chime sounds in the building",
        "it starts to rain outside",
        "someone knocks on the door",
        "the air conditioner stops",
        "a delivery arrives",
        "the internet goes down for a moment",
        "people in the next room laugh loudly",
        "the smell of coffee spreads through the room",
        "a phone on another desk keeps ringing",
        "the cleaning robot comes in",
        "somebody brings sweets from a trip for everyone",
        "a fire drill announcement is heard",
        "a pile of papers slides off a shelf",
        "the lights flicker",
        "a crow sits down outside the window",
    ),
}


IDEAS_OFFERED = 4  # suggestions per event; the manager picks one that fits, writes its own, or none


def next_ideas(scenario: str, session_id: uuid.UUID, happened: int) -> tuple[str, ...]:
    """Suggestions for a session's next event, after ``happened`` events: the next few of its
    scenario's ideas in the session's order. Only suggestions: the place or the talk may suit
    none of them (ADR 014, revised 2026-12-14)."""
    return tuple(next_idea(scenario, session_id, happened + n) for n in range(IDEAS_OFFERED))


def next_idea(scenario: str, session_id: uuid.UUID, happened: int) -> str:
    """The idea for a session's next event, after ``happened`` events."""
    ideas = list(IDEAS.get(scenario) or IDEAS["free_conversation"])
    random.Random(session_id.int).shuffle(ideas)  # noqa: S311 - variety, not security
    return ideas[happened % len(ideas)]
