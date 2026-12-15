"""The partner's embedding memory (ADR 041).

**Writing** (background, analysis lane, never on the reply path). After each reply, the learner's
turn is embedded twice:
- ``exchange``: what the learner said and what the partner answered, for later in this session;
- ``learner``: what the learner said alone, for their later sessions.

Write-time rules:
- Only the current transcript revision is used, and the write is dropped if the transcript changed
  while embedding. An edit queues a new job, which replaces the items.
- Lines of a session that may involve someone under 18 never become long-term memory (ADR 021).
- Very short lines ("はい") are not stored as long-term memory.
- Text is cut to ``MAX_CHARS``.

**Recall** (on the reply path, bounded by ``MEMORY_RECALL_TIMEOUT_SECONDS``). Only when there is
something to search:
- exchanges of this session that have left the history budget;
- or, for a partner who knows the learner (ADR 026), what the learner said in earlier sessions.

The latest learner line is embedded, the stored vectors are searched exactly (no vector index:
at most ``MEMORY_LONG_TERM_MAX_ITEMS`` long-term items plus this session's), and the best
``MEMORY_RECALL_K`` of each kind that stand at least ``MEMORY_MIN_MARGIN`` above the query's
baseline (see ``BACKGROUND``) are given to the partner as quoted lines. Any failure (no
embedding service, timeout, open breaker) means no recall, never a failed reply.
"""

from __future__ import annotations

import asyncio
import logging
import re
import statistics
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import and_, delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.settings import Settings
from app.db.models import ConversationSession, Job, MemoryItem, TranscriptRevision
from app.db.models import Turn as TurnRow
from app.domain.ages import may_involve_minor
from app.domain.personas import relationship
from app.domain.setup import load_setup
from app.jobs.queue import enqueue
from app.providers.embeddings import cosine
from app.providers.errors import ProviderError
from app.providers.protocols import EmbeddingModel
from app.providers.types import ConversationContext

log = logging.getLogger(__name__)

KIND_EMBED_MEMORY = "embed_memory"
MIN_LEARNER_CHARS = 6  # shorter lines carry nothing worth recalling in another session
MAX_CHARS = 400


def embed_dedupe_key(turn_id: uuid.UUID, revision_no: int) -> str:
    return f"embed_memory:{turn_id}:{revision_no}"


async def enqueue_embed(db: AsyncSession, turn_id: uuid.UUID, revision_no: int, *, max_attempts: int) -> None:
    """Queue embedding of a learner turn's revision. Does not commit."""
    await enqueue(
        db,
        kind=KIND_EMBED_MEMORY,
        lane="analysis",
        dedupe_key=embed_dedupe_key(turn_id, revision_no),
        payload={"turn_id": str(turn_id), "revision_no": revision_no},
        max_attempts=max_attempts,
    )


async def was_embedded(db: AsyncSession, turn_id: uuid.UUID) -> bool:
    """Whether the turn has memory or an embedding job (any state) for any revision."""
    if await db.scalar(select(MemoryItem.id).where(MemoryItem.turn_id == turn_id).limit(1)):
        return True
    prefix = f"embed_memory:{turn_id}:"
    return bool(
        await db.scalar(select(Job.id).where(Job.dedupe_key.startswith(prefix, autoescape=True)).limit(1))
    )


async def forget_turn(db: AsyncSession, turn_id: uuid.UUID) -> None:
    """Delete a turn's memory items, e.g. when the reply they quote is deleted. Does not commit."""
    await db.execute(delete(MemoryItem).where(MemoryItem.turn_id == turn_id))


@dataclass(frozen=True)
class _Source:
    owner: uuid.UUID
    session_id: uuid.UUID
    learner_text: str
    reply_text: str | None
    long_term_ok: bool


def _cut(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_CHARS else text[: MAX_CHARS - 1] + "…"


# A line that ends as a question tells nothing about the learner; stored, repeats of the same
# question outranked the answer they asked about and took every slot (ADR 041, poisoning test).
_QUESTION = re.compile(r"(?:[?？]|(?:か|かな|っけ)[。、…!！]*)\s*$")


def is_question(text: str) -> bool:
    return bool(_QUESTION.search(text.strip()))


def exchange_text(learner: str, reply: str | None) -> str:
    return f"Learner: {_cut(learner)}" + (f"\nYou: {_cut(reply)}" if reply else "")


async def _source(db: AsyncSession, turn_id: uuid.UUID, revision_no: int) -> _Source | None:
    from app.services.turns import heard_text

    turn = await db.get(TurnRow, turn_id)
    if turn is None or turn.speaker != "learner" or turn.current_revision_no != revision_no:
        return None  # gone, or edited since: the newer revision has its own job
    session = await db.get(ConversationSession, turn.session_id)
    if session is None or session.status == "deleting":
        return None
    text = await db.scalar(
        select(TranscriptRevision.text).where(
            TranscriptRevision.turn_id == turn_id, TranscriptRevision.revision_no == revision_no
        )
    )
    if not text or not text.strip():
        return None
    reply = await db.scalar(
        select(TurnRow).where(TurnRow.in_reply_to_turn_id == turn_id, TurnRow.status == "completed")
    )
    reply_text = (
        (await heard_text(db, reply) if reply.ai_interrupted_at else reply.ai_text) if reply else None
    )
    said = await db.scalars(
        select(TranscriptRevision.text)
        .join(TurnRow, TurnRow.id == TranscriptRevision.turn_id)
        .where(TurnRow.session_id == session.id)
    )
    replies = await db.scalars(select(TurnRow.ai_text).where(TurnRow.session_id == session.id))
    return _Source(
        owner=session.owner_user_id,
        session_id=session.id,
        learner_text=text,
        reply_text=reply_text,
        long_term_ok=len(text.strip()) >= MIN_LEARNER_CHARS
        and not is_question(text)
        and not may_involve_minor([*said, *replies, *_described(session)]),
    )


def _described(session: ConversationSession) -> list[str | None]:
    """What the learner wrote about the scene, the partner and themselves (ADR 017, 026)."""
    setup = load_setup(session.setup)
    return [setup.situation, setup.partner, setup.learner] if setup else []


async def index_turn(
    sessionmaker: async_sessionmaker[AsyncSession],
    embedder: EmbeddingModel,
    turn_id: uuid.UUID,
    revision_no: int,
) -> int:
    """Embed one learner turn's revision and store it. Returns the number of items written."""
    async with sessionmaker() as db:
        source = await _source(db, turn_id, revision_no)
    if source is None:
        return 0
    items: list[tuple[str, str]] = [("exchange", exchange_text(source.learner_text, source.reply_text))]
    if source.long_term_ok:
        items.append(("learner", _cut(source.learner_text)))
    embedded = await embedder.embed([text for _, text in items], purpose="passage")
    async with sessionmaker() as db:
        turn = await db.get(TurnRow, turn_id, with_for_update=True)
        if turn is None or turn.current_revision_no != revision_no:
            await db.rollback()
            return 0  # edited while embedding: drop the stale write
        await db.execute(delete(MemoryItem).where(MemoryItem.turn_id == turn_id))
        for (kind, text), vector in zip(items, embedded.vectors, strict=True):
            db.add(
                MemoryItem(
                    owner_user_id=source.owner,
                    session_id=source.session_id,
                    turn_id=turn_id,
                    revision_no=revision_no,
                    kind=kind,
                    text=text,
                    model_id=embedded.model_id,
                    embedding=list(vector),
                )
            )
        await db.commit()
    return len(items)


@dataclass(frozen=True)
class Recalled:
    recalled: tuple[str, ...] = ()  # this session, in the order they were said
    remembered: tuple[str, ...] = ()  # earlier sessions, oldest first
    searched: int = 0
    ms: int = 0


# Everyday lines with no facts in them: how similar a query is to these is its baseline. e5-style
# models put every score in a narrow band (about 0.77-0.87 in scripts/eval_memory.py), so a fixed
# similarity cannot tell a real match from small talk; how far a match stands above the baseline
# can. Fixed lines, so the baseline does not depend on how many memories are being searched.
BACKGROUND = (
    "うん、そうだね。",
    "ありがとうございます。",
    "それはいいですね。",
    "ちょっと待ってください。",
    "なるほど。",
    "また今度話しましょう。",
    "今日は寒いですね。",
    "どこに行きましたか？",
    "よくわかりません。",
    "そうなんだ、知らなかった。",
    "それで、どうなったの？",
    "おはようございます。",
    "大丈夫ですよ。",
    "もう一回言ってください。",
    "楽しかったです。",
    "何を食べましたか？",
    "すごいですね。",
    "じゃあ、またね。",
    "本当ですか？",
    "時間がありません。",
)


def background_texts(kind: str) -> list[str]:
    """In the stored form of ``kind``: exchanges pair each line with the next as the reply."""
    if kind == "learner":
        return list(BACKGROUND)
    return [exchange_text(a, b) for a, b in zip(BACKGROUND, BACKGROUND[1:] + BACKGROUND[:1], strict=True)]


_backgrounds: dict[tuple[str, str], list[tuple[float, ...]]] = {}  # (model_id, kind): vectors


async def _background(embedder: EmbeddingModel, kind: str) -> list[tuple[float, ...]]:
    key = (embedder.model_id, kind)
    if key not in _backgrounds:  # once per process and model; under the recall time limit
        _backgrounds[key] = list((await embedder.embed(background_texts(kind), purpose="passage")).vectors)
    return _backgrounds[key]


def baseline(query: Sequence[float], background: Sequence[Sequence[float]]) -> float:
    return statistics.median(cosine(query, b) for b in background)


def best(
    query: Sequence[float],
    rows: Sequence[tuple[MemoryItem, int]],
    *,
    k: int,
    base: float,
    min_margin: float,
) -> list[tuple[float, MemoryItem, int]]:
    """The ``k`` rows that stand out most above ``base``, by at least ``min_margin``."""
    scored = [
        (cosine(query, row.embedding) - base, row, seq)
        for row, seq in rows
        if len(row.embedding) == len(query)
    ]
    scored = [s for s in scored if s[0] >= min_margin]
    scored.sort(key=lambda s: -s[0])
    return scored[:k]


def _facts(rows: Sequence[tuple[MemoryItem, int]]) -> list[tuple[MemoryItem, int]]:
    """Long-term candidates without questions (stored before they were refused) and without
    repeats: of identical lines only the newest counts."""
    newest: dict[str, tuple[MemoryItem, int]] = {}
    for row, seq in rows:
        if is_question(row.text):
            continue
        if row.text not in newest or row.created_at > newest[row.text][0].created_at:
            newest[row.text] = (row, seq)
    return list(newest.values())


def knows_learner(context: ConversationContext) -> bool:
    return relationship(context.scenario, context.target_register, context.setup) != "stranger"


async def _candidates(
    db: AsyncSession, settings: Settings, session: ConversationSession, context: ConversationContext
) -> tuple[list[tuple[MemoryItem, int]], list[tuple[MemoryItem, int]]]:
    current = and_(TurnRow.id == MemoryItem.turn_id, TurnRow.current_revision_no == MemoryItem.revision_no)
    here: list[tuple[MemoryItem, int]] = []
    if context.history_from is not None:
        here = [
            (row, seq)
            for row, seq in (
                await db.execute(
                    select(MemoryItem, TurnRow.sequence_no)
                    .join(TurnRow, current)
                    .where(
                        MemoryItem.session_id == session.id,
                        MemoryItem.kind == "exchange",
                        TurnRow.sequence_no < context.history_from,
                    )
                )
            ).all()
        ]
    earlier: list[tuple[MemoryItem, int]] = []
    if settings.memory_long_term and settings.memory_long_term_max_items > 0 and knows_learner(context):
        earlier = [
            (row, seq)
            for row, seq in (
                await db.execute(
                    select(MemoryItem, TurnRow.sequence_no)
                    .join(TurnRow, current)
                    .join(ConversationSession, ConversationSession.id == MemoryItem.session_id)
                    .where(
                        MemoryItem.owner_user_id == session.owner_user_id,  # owner-scoped
                        MemoryItem.kind == "learner",
                        MemoryItem.session_id != session.id,
                        ConversationSession.status != "deleting",
                    )
                    .order_by(MemoryItem.created_at.desc())
                    .limit(settings.memory_long_term_max_items)
                )
            ).all()
        ]
    return here, earlier


async def recall(
    db: AsyncSession,
    embedder: EmbeddingModel | None,
    settings: Settings,
    session: ConversationSession,
    context: ConversationContext,
) -> Recalled:
    """What the partner should be reminded of for this reply; empty on any failure."""
    query = context.learner_text.strip()
    if embedder is None or settings.memory_recall_k == 0 or not query or context.reacting:
        return Recalled()
    started = time.monotonic()
    here, earlier = await _candidates(db, settings, session, context)
    if not here and not earlier:
        return Recalled()
    try:
        async with asyncio.timeout(settings.memory_recall_timeout_seconds):
            embedded = await embedder.embed([query], purpose="query")
            exchanges = await _background(embedder, "exchange") if here else []
            learners = await _background(embedder, "learner") if earlier else []
    except (ProviderError, TimeoutError) as exc:
        log.warning(
            "memory recall skipped", extra={"session_id": str(session.id), "error": type(exc).__name__}
        )
        return Recalled()
    [vector] = embedded.vectors
    k, margin = settings.memory_recall_k, settings.memory_min_margin
    found_here = best(vector, here, k=k, base=baseline(vector, exchanges), min_margin=margin) if here else []
    found_earlier = (
        best(vector, _facts(earlier), k=k, base=baseline(vector, learners), min_margin=margin)
        if earlier
        else []
    )
    # Checked again when read: a line that suggests a minor is never carried into a new session.
    # Oldest first, so the partner can tell a correction from what it corrects: in a poisoning
    # test, given the two most similar first, it kept the older name (ADR 041).
    remembered = tuple(
        r.text
        for _, r, _ in sorted(found_earlier, key=lambda s: s[1].created_at)
        if not may_involve_minor([r.text])
    )
    return Recalled(
        recalled=tuple(r.text for _, r, _ in sorted(found_here, key=lambda s: s[2])),
        remembered=remembered,
        searched=len(here) + len(earlier),
        ms=round((time.monotonic() - started) * 1000),
    )
