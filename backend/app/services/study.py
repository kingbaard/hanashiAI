"""Study lists, review and post-session suggestions (ADR 032 words, ADR 033 grammar; FR-053,
FR-062/063, FR-090).

Every lookup and change is scoped to the owner. Saved words take their meaning from the
dictionary when saved; the model only proposes which words, and its proposals are kept only if
the word occurs in the session and the dictionary has it. Grammar points come only from the
catalogue (``app.domain.grammar_catalog``).
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ConversationSession, StudyItem, StudyList, StudyReview, StudySuggestions, User
from app.db.models import Turn as TurnRow
from app.domain import grammar_catalog
from app.domain import study as schedule
from app.jobs.queue import enqueue
from app.providers.errors import ProviderError
from app.providers.jmdict import katakana_to_hiragana
from app.providers.protocols import AnalysisModel, DictionaryProvider
from app.providers.types import (
    DictionaryCandidate,
    GrammarSuggestionOutput,
    StudySuggestionInput,
    StudySuggestionOutput,
    SuggestedWord,
)
from app.schemas.dictionary import Ruby
from app.schemas.study import (
    Intervals,
    ReviewCard,
    ReviewQueue,
    StudyItemOut,
    StudyListOut,
    StudySuggestionsOut,
    SuggestedStudyItem,
)
from app.services import session_summary
from app.services.errors import DomainError, NotFound
from app.services.turns import _owned_session, current_revision, heard_text
from app.text.tokens import furigana, words

KIND_SUGGEST_STUDY = "suggest_study"
DEFAULT_LISTS = {"vocabulary": "My words", "grammar": "My grammar"}
_REVIEW_LIMIT = 50


class ListNameTaken(DomainError):
    code = "list_name_taken"
    status_code = 409


class AlreadyInList(DomainError):
    code = "already_in_list"
    status_code = 409


class UnknownEntry(DomainError):
    code = "unknown_entry"
    status_code = 404


class SessionNotEnded(DomainError):
    code = "session_not_ended"
    status_code = 409


# ------------------------------------------------------------------ lists


async def _list(db: AsyncSession, owner: User, list_id: uuid.UUID) -> StudyList:
    row = await db.scalar(
        select(StudyList).where(StudyList.id == list_id, StudyList.owner_user_id == owner.id)
    )
    if row is None:
        raise NotFound("list not found")
    return row


async def default_list(db: AsyncSession, owner: User, kind: str = "vocabulary") -> StudyList:
    """The learner's first list of this kind, made on first use. Does not commit."""
    row = await db.scalar(
        select(StudyList)
        .where(StudyList.owner_user_id == owner.id, StudyList.kind == kind)
        .order_by(StudyList.created_at)
        .limit(1)
    )
    if row is None:
        row = StudyList(owner_user_id=owner.id, kind=kind, name=DEFAULT_LISTS[kind])
        db.add(row)
        await db.flush()
    return row


async def lists(db: AsyncSession, owner: User, now: datetime | None = None) -> list[StudyListOut]:
    now = now or datetime.now(UTC)
    kinds = set((await db.scalars(select(StudyList.kind).where(StudyList.owner_user_id == owner.id))).all())
    if kinds != set(DEFAULT_LISTS):
        for kind in DEFAULT_LISTS:
            if kind not in kinds:
                await default_list(db, owner, kind)
        await db.commit()
    new = StudyItem.reviews == 0
    rows = await db.execute(
        select(
            StudyList,
            func.count(StudyItem.id),
            func.count(case(((~new) & (StudyItem.due_at <= now), 1))),
            func.count(case((new, 1))),
        )
        .outerjoin(StudyItem, StudyItem.list_id == StudyList.id)
        .where(StudyList.owner_user_id == owner.id)
        .group_by(StudyList.id)
        .order_by(StudyList.kind.desc(), StudyList.created_at)
    )
    return [
        StudyListOut(id=s.id, name=s.name, kind=s.kind, total=total, due=due, new=fresh)
        for s, total, due, fresh in rows.all()
    ]


async def _count(db: AsyncSession, owner: User, list_id: uuid.UUID, now: datetime) -> StudyListOut:
    return next(s for s in await lists(db, owner, now) if s.id == list_id)


async def create_list(db: AsyncSession, owner: User, name: str, kind: str) -> StudyListOut:
    name = name.strip()
    if await db.scalar(
        select(StudyList.id).where(
            StudyList.owner_user_id == owner.id, StudyList.kind == kind, StudyList.name == name
        )
    ):
        raise ListNameTaken(f"you already have a list called {name}")
    row = StudyList(owner_user_id=owner.id, kind=kind, name=name)
    db.add(row)
    await db.commit()
    return StudyListOut(id=row.id, name=row.name, kind=kind, total=0, due=0, new=0)


async def rename_list(db: AsyncSession, owner: User, list_id: uuid.UUID, name: str) -> StudyListOut:
    row = await _list(db, owner, list_id)
    name = name.strip()
    if name != row.name and await db.scalar(
        select(StudyList.id).where(
            StudyList.owner_user_id == owner.id, StudyList.kind == row.kind, StudyList.name == name
        )
    ):
        raise ListNameTaken(f"you already have a list called {name}")
    row.name = name
    await db.commit()
    return await _count(db, owner, list_id, datetime.now(UTC))


async def delete_list(db: AsyncSession, owner: User, list_id: uuid.UUID) -> None:
    await _list(db, owner, list_id)
    await db.execute(delete(StudyList).where(StudyList.id == list_id, StudyList.owner_user_id == owner.id))
    await db.commit()


# ------------------------------------------------------------------ items


def _ruby(expression: str, reading: str) -> list[Ruby]:
    if not reading:  # a grammar point's label
        return [Ruby(text=expression, reading=None)]
    return [Ruby(text=r.text, reading=r.reading) for r in furigana(expression, reading)]


GRAMMAR_SENSE = 1  # a grammar item's sense_index: points have one meaning


def _point_meaning(point: grammar_catalog.GrammarPoint) -> str:
    return f"{point.label}: {point.explanation}"


def item_out(row: StudyItem) -> StudyItemOut:
    return StudyItemOut(
        id=row.id,
        list_id=row.list_id,
        kind=row.kind,
        entry_id=row.entry_id,
        sense_index=row.sense_index,
        expression=row.expression,
        reading=row.reading,
        ruby=_ruby(row.expression, row.reading),
        meaning=row.meaning,
        note=row.note,
        source_sentence=row.source_sentence,
        source_session_id=row.source_session_id,
        due_at=row.due_at,
        reviews=row.reviews,
        lapses=row.lapses,
    )


async def items(db: AsyncSession, owner: User, list_id: uuid.UUID) -> list[StudyItemOut]:
    await _list(db, owner, list_id)
    rows = await db.scalars(
        select(StudyItem)
        .where(StudyItem.list_id == list_id, StudyItem.owner_user_id == owner.id)
        .order_by(StudyItem.created_at.desc())
    )
    return [item_out(r) for r in rows.all()]


async def _turn_sentence(db: AsyncSession, owner: User, turn_id: uuid.UUID) -> tuple[uuid.UUID, str] | None:
    """The session and text of one of the owner's turns, as the learner last had it."""
    turn = await db.scalar(
        select(TurnRow)
        .join(ConversationSession, ConversationSession.id == TurnRow.session_id)
        .where(TurnRow.id == turn_id, ConversationSession.owner_user_id == owner.id)
    )
    if turn is None:
        return None
    if turn.speaker == "learner":
        revision = await current_revision(db, turn)
        text = revision.text if revision else ""
    else:
        text = await heard_text(db, turn)
    return (turn.session_id, text) if text else None


async def add_item(
    db: AsyncSession,
    owner: User,
    dictionary: DictionaryProvider,
    *,
    list_id: uuid.UUID,
    entry_id: str,
    sense_index: int,
    source_turn_id: uuid.UUID | None = None,
    note: str | None = None,
) -> StudyItemOut:
    """Saves one dictionary sense, with its glosses as the dictionary gives them now (FR-053), or,
    to a grammar list, one catalogue grammar point (``entry_id`` its ID, ``sense_index`` 1)."""
    target = await _list(db, owner, list_id)
    if target.kind == "grammar":
        point = grammar_catalog.get(entry_id)
        if point is None or sense_index != GRAMMAR_SENSE:
            raise UnknownEntry("the grammar catalogue has no such point")
        expression, reading, meaning = point.label_ja, "", _point_meaning(point)
        version = grammar_catalog.CATALOG_VERSION
    else:
        entry = dictionary.get_entry(entry_id)
        sense = next((s for s in entry.senses if s.sense_index == sense_index), None) if entry else None
        if entry is None or sense is None:
            raise UnknownEntry("the dictionary has no such entry or sense")
        expression = entry.writings[0] if entry.writings else entry.readings[0]
        reading = katakana_to_hiragana(entry.readings[0]) if entry.writings else entry.readings[0]
        meaning = "; ".join(sense.glosses)
        version = dictionary.get_version().dataset_version
    if await db.scalar(
        select(StudyItem.id).where(
            StudyItem.list_id == list_id, StudyItem.entry_id == entry_id, StudyItem.sense_index == sense_index
        )
    ):
        raise AlreadyInList(f"already in {target.name}")
    source = await _turn_sentence(db, owner, source_turn_id) if source_turn_id else None
    now = datetime.now(UTC)
    card = schedule.new_card(now)
    row = StudyItem(
        owner_user_id=owner.id,
        list_id=list_id,
        kind=target.kind,
        entry_id=entry_id,
        sense_index=sense_index,
        expression=expression,
        reading=reading,
        meaning=meaning,
        dictionary_version=version,
        note=note,
        source_session_id=source[0] if source else None,
        source_turn_id=source_turn_id if source else None,
        source_sentence=source[1] if source else None,
        card=card,
        due_at=schedule.due_at(card),
    )
    db.add(row)
    await db.commit()
    return item_out(row)


async def delete_item(db: AsyncSession, owner: User, item_id: uuid.UUID) -> None:
    result = await db.execute(
        delete(StudyItem).where(StudyItem.id == item_id, StudyItem.owner_user_id == owner.id)
    )
    if not result.rowcount:  # type: ignore[attr-defined]
        raise NotFound("item not found")
    await db.commit()


async def forget_session(db: AsyncSession, session_id: uuid.UUID) -> None:
    """Deleting a session removes its sentences from saved words (FR-100); the words stay.
    Does not commit."""
    await db.execute(
        update(StudyItem)
        .where(StudyItem.source_session_id == session_id)
        .values(source_sentence=None, source_session_id=None, source_turn_id=None)
    )


# ------------------------------------------------------------------ review


def _intervals(card: dict[str, Any], now: datetime) -> Intervals:
    found = schedule.intervals(card, now)
    return Intervals(**{r: max(0, round(d.total_seconds())) for r, d in found.items()})


async def review_queue(
    db: AsyncSession,
    owner: User,
    *,
    list_id: uuid.UUID | None = None,
    kind: str = "vocabulary",
    limit: int = 20,
) -> ReviewQueue:
    """Items of one kind due now: reviewed ones longest overdue first, then new ones in the order
    saved. Words are reviewed as flashcards, grammar points with drills."""
    now = datetime.now(UTC)
    if list_id is not None:
        await _list(db, owner, list_id)
    where = [StudyItem.owner_user_id == owner.id, StudyItem.kind == kind, StudyItem.due_at <= now]
    if list_id is not None:
        where.append(StudyItem.list_id == list_id)
    total = await db.scalar(select(func.count()).select_from(StudyItem).where(*where)) or 0
    rows = await db.scalars(
        select(StudyItem)
        .where(*where)
        .order_by((StudyItem.reviews == 0).asc(), StudyItem.due_at, StudyItem.created_at)
        .limit(min(limit, _REVIEW_LIMIT))
    )
    return ReviewQueue(
        items=[ReviewCard(item=item_out(r), intervals=_intervals(r.card, now)) for r in rows.all()],
        due_total=total,
    )


async def answer(
    db: AsyncSession,
    owner: User,
    item_id: uuid.UUID,
    rating: schedule.StudyRating,
    client_review_id: uuid.UUID,
) -> ReviewCard:
    """Records one review and reschedules the card. A repeat with the same ``client_review_id``
    changes nothing (a retried request never counts twice)."""
    row = await db.scalar(
        select(StudyItem)
        .where(StudyItem.id == item_id, StudyItem.owner_user_id == owner.id)
        .with_for_update()
    )
    if row is None:
        raise NotFound("item not found")
    now = datetime.now(UTC)
    done = await db.scalar(
        select(StudyReview.id).where(
            StudyReview.owner_user_id == owner.id, StudyReview.client_review_id == client_review_id
        )
    )
    if done is None:
        card = schedule.review(row.card, rating, now)
        row.card, row.due_at = card, schedule.due_at(card)
        row.reviews += 1
        row.lapses += rating == "again" and row.reviews > 1
        db.add(
            StudyReview(
                owner_user_id=owner.id,
                item_id=row.id,
                client_review_id=client_review_id,
                rating=rating,
                reviewed_at=now,
                due_after=row.due_at,
            )
        )
    await db.commit()
    return ReviewCard(item=item_out(row), intervals=_intervals(row.card, now))


# ------------------------------------------------------------------ suggestions


async def enqueue_suggestions(
    db: AsyncSession, session: ConversationSession, *, max_attempts: int, again: bool = False
) -> None:
    """Asks for words to study after a session (ADR 032), after its summary. Does not commit."""
    row = await db.get(StudySuggestions, session.id)
    if row is None:
        db.add(StudySuggestions(session_id=session.id, owner_user_id=session.owner_user_id))
    elif again:
        row.state, row.items, row.dropped, row.ready_at = "pending", [], 0, None
    else:
        return
    await enqueue(
        db,
        kind=KIND_SUGGEST_STUDY,
        lane="analysis",
        dedupe_key=f"{KIND_SUGGEST_STUDY}:{session.id}:{uuid.uuid4() if again else 'end'}",
        payload={"session_id": str(session.id)},
        max_attempts=max_attempts,
        priority=-20,
    )


async def suggestion_input(
    db: AsyncSession, session: ConversationSession, owner_profile_level: str, explanation_language: str
) -> tuple[StudySuggestionInput, dict[str, tuple[uuid.UUID, str]]]:
    """The finished conversation with labelled lines, and each label's turn and text."""
    snapshot = await session_summary.load_snapshot(db, session)
    labels = {r.turn_id: r for r in snapshot.replies}
    lines: list[str] = []
    by_label: dict[str, tuple[uuid.UUID, str]] = {}
    partner = 0
    for turn in (
        await db.scalars(
            select(TurnRow).where(TurnRow.session_id == session.id).order_by(TurnRow.sequence_no)
        )
    ).all():
        if turn.speaker == "learner":
            reply = labels.get(turn.id)
            if reply is None:
                continue
            label, who, text = reply.label, "Learner", reply.text
        elif turn.status == "completed" or turn.ai_interrupted_at is not None:
            text = await heard_text(db, turn)
            if not text:
                continue
            partner += 1
            label, who = f"P{partner}", "Partner"
        else:
            continue
        by_label[label] = (turn.id, text)
        lines.append(f"{label} {who}: {text}")
    corrections = [
        f"{reply.label}: 「{item.original_text}」 → 「{item.suggestion}」 ({item.explanation})"
        for reply, item in await session_summary.accepted_findings(db, snapshot)
        if item.suggestion and item.disposition in ("correction", "suggestion")
    ]
    return (
        StudySuggestionInput(
            scenario=session.scenario,
            target_register=session.register,
            skill_level=owner_profile_level,
            explanation_language=explanation_language,
            turns=tuple(lines),
            corrections=tuple(corrections),
        ),
        by_label,
    )


def _hira(text: str) -> str:
    return str(katakana_to_hiragana(text))


_WORD = re.compile(r"[a-z]+")


def _choose(
    word: SuggestedWord, candidates: list[DictionaryCandidate]
) -> tuple[DictionaryCandidate, int] | None:
    """The entry written as the word (or read as it) whose reading the model gave, and the sense
    whose glosses share most words with the model's meaning (the first sense on a tie)."""
    fitting = [
        c
        for c in candidates
        if (c.writing == word.word or _hira(c.reading) == _hira(word.word))
        and _hira(c.reading) == _hira(word.reading)
    ] or [c for c in candidates if c.writing == word.word or _hira(c.reading) == _hira(word.word)]
    if not fitting or not fitting[0].senses:
        return None
    entry = fitting[0]
    wanted = set(_WORD.findall(word.meaning.lower()))
    best = max(
        entry.senses,
        key=lambda s: (len(wanted & set(_WORD.findall(" ".join(s.glosses).lower()))), -s.sense_index),
    )
    return entry, best.sense_index


def _occurs(word: SuggestedWord, text: str, lemmas: set[str]) -> bool:
    return word.word in text or word.word in lemmas


def check_words(
    output: StudySuggestionOutput,
    context: StudySuggestionInput,
    by_label: dict[str, tuple[uuid.UUID, str]],
    dictionary: DictionaryProvider,
) -> tuple[list[dict[str, Any]], int]:
    """Keeps the proposed words that occur in the session or its corrections and that the
    dictionary has; their meanings come from the dictionary. Returns the kept items and how many
    were dropped."""
    text = "\n".join((*context.turns, *context.corrections))
    lemmas = {w.lemma for line in (*context.turns, *context.corrections) for w in words(line)}
    version = dictionary.get_version().dataset_version
    kept: list[dict[str, Any]] = []
    seen: set[tuple[str, int]] = set()
    for word in output.words:
        if not _occurs(word, text, lemmas):
            continue
        source = by_label.get(word.turn.strip().upper())
        chosen = _choose(
            word,
            dictionary.lookup(
                surface=word.word,
                lemma=word.word,
                reading=word.reading,
                context=source[1] if source else None,
            ),
        )
        if chosen is None:
            continue
        entry, sense_index = chosen
        if (entry.entry_id, sense_index) in seen:
            continue
        seen.add((entry.entry_id, sense_index))
        sense = next(s for s in entry.senses if s.sense_index == sense_index)
        kept.append(
            {
                "entry_id": entry.entry_id,
                "sense_index": sense_index,
                "expression": entry.writing or entry.reading,
                "reading": _hira(entry.reading) if entry.writing else entry.reading,
                "meaning": "; ".join(sense.glosses),
                "reason": word.reason,
                "source_turn_id": str(source[0]) if source else None,
                "source_sentence": source[1] if source else None,
                "dictionary_version": version,
            }
        )
    return kept, len(output.words) - len(kept)


def check_points(
    output: GrammarSuggestionOutput, by_label: dict[str, tuple[uuid.UUID, str]]
) -> tuple[list[dict[str, Any]], int]:
    """Keeps the proposed grammar points that are in the catalogue, once each."""
    kept: list[dict[str, Any]] = []
    for proposed in output.points:
        point = grammar_catalog.get(proposed.id)
        if point is None or any(k["entry_id"] == point.id for k in kept):
            continue
        source = by_label.get(proposed.turn.strip().upper())
        kept.append(
            {
                "kind": "grammar",
                "entry_id": point.id,
                "sense_index": GRAMMAR_SENSE,
                "expression": point.label_ja,
                "reading": "",
                "meaning": _point_meaning(point),
                "reason": proposed.reason,
                "source_turn_id": str(source[0]) if source else None,
                "source_sentence": source[1] if source else None,
                "dictionary_version": grammar_catalog.CATALOG_VERSION,
            }
        )
    return kept, len(output.points) - len(kept)


async def make_suggestions(
    db: AsyncSession,
    session_id: uuid.UUID,
    model: AnalysisModel,
    dictionary: DictionaryProvider,
    *,
    skill_level: str,
    explanation_language: str,
) -> None:
    """The ``suggest_study`` job: asks the model for words and for grammar points, checks them,
    stores them. A provider error is raised for the job to retry (nothing is written before);
    ``mark_failed`` records the final failure."""
    row = await db.get(StudySuggestions, session_id)
    session = await db.get(ConversationSession, session_id)
    if row is None or session is None or session.status == "deleting":
        return
    context, by_label = await suggestion_input(db, session, skill_level, explanation_language)
    await db.commit()  # nothing held while the model writes
    if not any(line.split(" ", 1)[0].startswith("R") for line in context.turns):
        output = StudySuggestionOutput(words=(), provider="none", model_id="none", prompt_version="none")
        grammar = GrammarSuggestionOutput(points=(), provider="none", model_id="none", prompt_version="none")
    else:
        output = await model.suggest_study(context)
        grammar = await model.suggest_grammar(context)
    kept, dropped = check_words(output, context, by_label, dictionary)
    points, unknown = check_points(grammar, by_label)
    kept, dropped = kept + points, dropped + unknown
    row = await db.get(StudySuggestions, session_id, with_for_update=True)
    if row is None:
        return
    row.state, row.items, row.dropped = "ready", kept, dropped
    row.provider, row.model_id = output.provider, output.model_id
    row.prompt_version = f"{output.prompt_version}+{grammar.prompt_version}"[:64]
    row.ready_at = datetime.now(UTC)
    await db.commit()


async def mark_failed(db: AsyncSession, session_id: uuid.UUID) -> None:
    row = await db.get(StudySuggestions, session_id, with_for_update=True)
    if row is not None and row.state == "pending":
        row.state = "failed"
    await db.commit()


async def suggestions(db: AsyncSession, owner: User, session_id: uuid.UUID) -> StudySuggestionsOut:
    await _owned_session(db, owner, session_id)
    row = await db.get(StudySuggestions, session_id)
    if row is None:
        return StudySuggestionsOut(
            state="none", items=[], dropped=0, model_id=None, prompt_version=None, is_fixture=False
        )
    saved: dict[tuple[str, int], list[uuid.UUID]] = {}
    if row.items:
        for entry_id, sense_index, list_id in (
            await db.execute(
                select(StudyItem.entry_id, StudyItem.sense_index, StudyItem.list_id).where(
                    StudyItem.owner_user_id == owner.id,
                    StudyItem.entry_id.in_({i["entry_id"] for i in row.items}),
                )
            )
        ).all():
            saved.setdefault((entry_id, sense_index), []).append(list_id)
    return StudySuggestionsOut(
        state=row.state,
        items=[
            SuggestedStudyItem(
                kind=i.get("kind", "vocabulary"),
                entry_id=i["entry_id"],
                sense_index=i["sense_index"],
                expression=i["expression"],
                reading=i["reading"],
                ruby=_ruby(i["expression"], i["reading"]),
                meaning=i["meaning"],
                reason=i["reason"],
                source_turn_id=uuid.UUID(i["source_turn_id"]) if i.get("source_turn_id") else None,
                source_sentence=i.get("source_sentence"),
                saved_in=saved.get((i["entry_id"], i["sense_index"]), []),
            )
            for i in row.items
        ],
        dropped=row.dropped,
        model_id=row.model_id,
        prompt_version=row.prompt_version,
        is_fixture=row.provider == "fake",
    )


async def ask_again(
    db: AsyncSession, owner: User, session_id: uuid.UUID, *, max_attempts: int
) -> StudySuggestionsOut:
    session = await _owned_session(db, owner, session_id, for_update=True)
    if session.status != "ended":
        await db.commit()
        raise SessionNotEnded("words are suggested once the session has ended")
    await enqueue_suggestions(db, session, max_attempts=max_attempts, again=True)
    await db.commit()
    return await suggestions(db, owner, session_id)


__all__ = ["KIND_SUGGEST_STUDY", "ProviderError"]
