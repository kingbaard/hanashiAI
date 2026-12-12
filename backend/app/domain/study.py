"""Study lists and their review schedule (ADR 032; PRD FR-053, FR-090).

Each saved item has one FSRS card (the ``fsrs`` library, its default parameters). Fuzzing is off,
so the interval shown on a rating button is the one that rating gives. Times are UTC.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from fsrs import Card, Rating, Scheduler
from fsrs.card import CardDict

StudyRating = Literal["again", "hard", "good", "easy"]
RATINGS: tuple[StudyRating, ...] = ("again", "hard", "good", "easy")
_RATING = {"again": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}

SCHEDULER = Scheduler(enable_fuzzing=False)


def new_card(now: datetime | None = None) -> dict[str, Any]:
    """A card that is due now and has never been reviewed."""
    return dict(Card(due=now or datetime.now(UTC)).to_dict())


def _card(card: dict[str, Any]) -> Card:
    return Card.from_dict(cast(CardDict, card))


def due_at(card: dict[str, Any]) -> datetime:
    return _card(card).due


def review(card: dict[str, Any], rating: StudyRating, now: datetime) -> dict[str, Any]:
    """The card after one review."""
    after, _ = SCHEDULER.review_card(_card(card), _RATING[rating], now)
    return dict(after.to_dict())


def intervals(card: dict[str, Any], now: datetime) -> dict[StudyRating, timedelta]:
    """How long until the card is due again after each rating."""
    before = _card(card)
    return {r: SCHEDULER.review_card(before, _RATING[r], now)[0].due - now for r in RATINGS}


def is_new(card: dict[str, Any]) -> bool:
    return card.get("last_review") is None
