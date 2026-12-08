"""Session objectives (ADR 011): optional goals the learner tries to reach by speaking.

When a learner asks for them, a model writes a few objectives for the session (scenario, level,
and the restaurant's real menu); the server checks them here. If the model fails, the session
gets template objectives instead, so it never waits on generation. The scene manager ticks
objectives off through a tool, checked in ``app.domain.scenes.apply_calls``. The AI partner is
not told the objectives: steering the conversation toward them is the learner's practice.

Objective IDs (``o1`` …) are stored in scene states; template texts are product content.
"""

from __future__ import annotations

import random
import re
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict

MIN_OBJECTIVES = 2
MAX_OBJECTIVES = 4
TARGET_OBJECTIVES = 3
MAX_TEXT = 140  # characters

ObjectivesSource = Literal["model", "template"]
Language = Literal["en", "ja"]


class Objective(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    text: str


class ObjectiveMet(BaseModel):
    """An objective the scene manager judged reached after this AI reply."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    objective_id: str
    turn_id: str


_SPACE = re.compile(r"\s+")
_BULLET = re.compile(r"^(?:[-*•・]|\d+[.)、．])\s*")


def clean_objectives(texts: list[str]) -> tuple[Objective, ...] | None:
    """Usable objectives from a model's list, or None if fewer than ``MIN_OBJECTIVES`` remain.
    Strips list markers and whitespace, drops blanks, duplicates and over-long texts, and keeps at
    most ``MAX_OBJECTIVES``."""
    kept: list[str] = []
    seen: set[str] = set()
    for raw in texts:
        if not isinstance(raw, str):
            continue
        text = _BULLET.sub("", _SPACE.sub(" ", raw).strip()).strip()
        key = text.casefold().rstrip(".。!！")
        if not text or len(text) > MAX_TEXT or key in seen:
            continue
        seen.add(key)
        kept.append(text)
        if len(kept) == MAX_OBJECTIVES:
            break
    if len(kept) < MIN_OBJECTIVES:
        return None
    return tuple(Objective(id=f"o{n}", text=t) for n, t in enumerate(kept, start=1))


# Fallback objectives per scenario: (English, Japanese). Things a learner does by speaking that a
# reader of the transcript can see.
TEMPLATES: dict[str, tuple[tuple[str, str], ...]] = {
    "restaurant": (
        ("Order a main dish.", "メインの料理を一つ注文する。"),
        ("Order a drink.", "飲み物を注文する。"),
        ("Ask the staff for a recommendation.", "店員におすすめを聞く。"),
        (
            "Ask about one dish on the menu (what it is, or its price).",
            "メニューの料理について一つ質問する（どんな料理か、値段など）。",
        ),
        ("Change or cancel part of your order.", "注文の一部を変更、または取り消す。"),
        ("Ask for the bill and pay.", "お会計をお願いして支払う。"),
    ),
    "travel": (
        ("Ask how to get to a place.", "ある場所への行き方を聞く。"),
        ("Ask how long it takes to get there.", "そこまでどのくらいかかるか聞く。"),
        ("Explain where you want to go and why.", "どこへ行きたいか、その理由も説明する。"),
        ("Ask which train, bus or exit to take.", "どの電車、バス、出口を使えばいいか聞く。"),
        (
            "Check that you understood by repeating the directions.",
            "道順を繰り返して、理解できたか確認する。",
        ),
        ("Thank the person and say goodbye.", "お礼を言って別れのあいさつをする。"),
    ),
    "work_school": (
        ("Explain a task you are working on.", "取り組んでいる作業を説明する。"),
        ("Ask a question to clarify a deadline or detail.", "締め切りや詳細を確認する質問をする。"),
        ("Ask for help or advice.", "助けやアドバイスを求める。"),
        ("Report how far you have got.", "どこまで進んだか報告する。"),
        ("Agree on a next step.", "次にやることを決める。"),
    ),
    "free_conversation": (
        ("Talk about something you did recently.", "最近したことについて話す。"),
        ("Ask your partner a question about themselves.", "相手自身について質問する。"),
        ("Give a reason for an opinion or preference.", "意見や好みの理由を言う。"),
        ("Describe a plan for the coming weekend.", "今度の週末の予定を説明する。"),
        ("React to something your partner said and follow it up.", "相手の話に反応して、話を広げる。"),
    ),
}


def template_objectives(scenario: str, session_id: uuid.UUID, language: Language) -> tuple[Objective, ...]:
    """``TARGET_OBJECTIVES`` template objectives, picked by the session ID (reproducible) and kept
    in template order, which roughly follows the course of the scene."""
    pool = TEMPLATES.get(scenario) or TEMPLATES["free_conversation"]
    rng = random.Random(session_id.int ^ 0x0B1EC7)  # noqa: S311 - variety, not security
    picked = sorted(rng.sample(range(len(pool)), min(TARGET_OBJECTIVES, len(pool))))
    texts = [pool[i][1 if language == "ja" else 0] for i in picked]
    return tuple(Objective(id=f"o{n}", text=t) for n, t in enumerate(texts, start=1))
