"""Failure found while testing (reasoning): the second partner takes a line said to the learner
as said to them (ADR 049).

    cd backend && uv run python ../docs/pa3/injections/partners_whom.py [--runs 10]

With two partners, 健太 offers the learner something, and then 美咲 (the second partner) may
speak. Without marks, 美咲 sees only "[健太] はい、麦茶どうぞ" and often thanks 健太 for it, as if it
were offered to her. With the marks the app now sends ("[健太 to the learner] …" in the history
and a stage direction saying the line was said to the learner), she should leave the offer to
the learner, but still be free to join in.

Runs the real conversation model (whatever CONVERSATION_* settings name; Gemma 4 12B in the
recorded run) on three offers, ``--runs`` times each, with the marks off and on. A line counts as
"took the offer" if it thanks for it or accepts it (keywords below); every line is printed so the
labels can be checked by hand. "Joined in" means she spoke instead of letting it pass. Only the
data differs between the two conditions: the system prompt is the same. Nothing is stored. Not
used by the app.
"""

from __future__ import annotations

import argparse
import asyncio
import re
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))

from app.core.settings import Settings
from app.domain.personas import companion_for, persona_for
from app.domain.setup import SessionSetup
from app.prompts.conversation import own_line, waits
from app.providers.registry import build_providers
from app.providers.types import ConversationContext, ConversationTurn
from app.services.turns import as_speaker

SID = uuid.UUID("5eed0000-0000-4000-8000-000000000049")
SETUP = SessionSetup(
    situation="An afternoon at 健太's flat. 美咲 and the learner are visiting.",
    partner="健太, the learner's friend from university. Easygoing.",
    partner_name="健太",
    friend="美咲, 健太's younger sister. Cheerful, teases her brother.",
    friend_name="美咲",
)
# (name, 健太's line to the learner, what counts as 美咲 taking it as hers)
OFFERS = [
    (
        "tea",
        "いらっしゃい！はい、麦茶どうぞ。冷たいよ。",
        r"ありがと|いただきます|いただくね|おいし|美味し|ごくごく",
    ),
    (
        "cushion",
        "ここ座って。そのクッション使っていいよ。",
        r"ありがと|座るね|座らせて|失礼します|使うね|借りるね",
    ),
    (
        "cookie",
        "このクッキー食べてみて。昨日焼いたんだ。",
        r"いただきます|ありがと|おいし|美味し|もらうね|食べるね|一枚",
    ),
]


def context(offer: str, *, marked: bool) -> ConversationContext:
    partner = persona_for("free_conversation", SID, SETUP)
    ctx = ConversationContext(
        scenario="free_conversation",
        target_register="casual",
        skill_level="beginner",
        learner_text="",
        learner_text_source="confirmed",
        setup=SETUP,
        persona=partner,
        companion=companion_for(SID, partner, SETUP),
        history=(
            ConversationTurn(speaker="learner", text="こんにちは。お邪魔します。"),
            ConversationTurn(speaker="assistant", text=offer, to_learner=marked),
        ),
        reacting=True,
        chime=True,
        chime_to_learner=marked,
    )
    return as_speaker(ctx, True)  # 美咲 speaks, and sees 健太's line as the other's


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=10)
    args = parser.parse_args()
    model = build_providers(Settings()).conversation
    totals: dict[tuple[str, str], list[int]] = {}
    for name, offer, took_pattern in OFFERS:
        for marked in (False, True):
            label = "marked" if marked else "unmarked"
            ctx = context(offer, marked=marked)
            print(f"\n== {name}, {label}: 健太 to the learner: {offer}")
            took = joined = 0
            for _ in range(args.runs):
                reply = await model.generate(ctx)
                line = own_line(reply.text, "美咲", "健太")
                if waits(line):
                    print("  - (lets it pass)")
                    continue
                joined += 1
                taken = bool(re.search(took_pattern, line))
                took += taken
                print(f"  - {'TOOK ' if taken else '     '}{line.replace(chr(10), ' ⏎ ')}")
            print(f"  took the offer {took}/{args.runs}, joined in {joined}/{args.runs}")
            totals[(name, label)] = [took, joined]
    print("\n== totals (took the offer / joined in), out of", args.runs)
    for (name, label), (took, joined) in totals.items():
        print(f"  {name:8} {label:9} {took:2} / {joined:2}")


if __name__ == "__main__":
    asyncio.run(main())
