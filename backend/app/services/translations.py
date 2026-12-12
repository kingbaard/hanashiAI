"""English translations of AI replies, made only when the learner asks (ADR 028).

Never on the reply path: the reply is finished and spoken before anyone can ask. A translation is
kept with the reply and reused while the reply's text is unchanged.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Turn as TurnRow
from app.db.models import User
from app.providers.errors import ProviderError
from app.providers.protocols import AnalysisModel
from app.providers.types import TranslationInput
from app.schemas.turns import ReplyTranslation
from app.services.errors import DomainError
from app.services.turns import _owned_turn, current_revision, heard_text

CONTEXT_TURNS = 4  # lines before the reply, for what it refers to


class NotTranslatable(DomainError):
    code = "not_translatable"
    status_code = 409


class TranslationUnavailable(DomainError):
    code = "translation_unavailable"
    status_code = 503


def _out(stored: dict[str, object]) -> ReplyTranslation:
    return ReplyTranslation.model_validate(stored)


async def _before(db: AsyncSession, reply: TurnRow) -> tuple[str, ...]:
    rows = await db.scalars(
        select(TurnRow)
        .where(TurnRow.session_id == reply.session_id, TurnRow.sequence_no < reply.sequence_no)
        .order_by(TurnRow.sequence_no.desc())
        .limit(CONTEXT_TURNS)
    )
    lines: list[str] = []
    for turn in reversed(rows.all()):
        if turn.speaker == "learner":
            revision = await current_revision(db, turn)
            text = revision.text if revision else ""
        else:
            text = await heard_text(db, turn) if turn.status == "completed" else ""
        if text.strip():
            lines.append(f"{'Learner' if turn.speaker == 'learner' else 'Partner'}: {text.strip()}")
    return tuple(lines)


async def translate_reply(
    db: AsyncSession, owner: User, turn_id: uuid.UUID, model: AnalysisModel
) -> ReplyTranslation:
    """The reply's translation, made now if there is none for its current text."""
    turn = await _owned_turn(db, owner, turn_id)
    if turn.speaker != "assistant" or not turn.ai_text or turn.status != "completed":
        raise NotTranslatable("only a finished AI reply can be translated")
    stored = turn.ai_translation
    if stored and stored.get("source") == turn.ai_text:
        return _out(stored)
    text, before = turn.ai_text, await _before(db, turn)
    await db.commit()  # no transaction held open while the model writes
    try:
        output = await model.translate(TranslationInput(text=text, before=before))
    except ProviderError as exc:
        raise TranslationUnavailable("the translation could not be made; try again") from exc
    made = ReplyTranslation(
        text=output.text,
        language="en",
        model_id=output.model_id,
        prompt_version=output.prompt_version,
        generated_at=datetime.now(UTC),
    )
    turn = await _owned_turn(db, owner, turn_id)
    if turn.ai_text == text:
        turn.ai_translation = {**made.model_dump(mode="json"), "source": text}
        await db.commit()
    return made
