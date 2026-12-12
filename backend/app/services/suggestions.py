"""What the learner could say next (/suggest) and ways to say something (/say), ADR 029.

Made only when the learner asks, never stored: they are help, not the learner's own words, and
nothing is counted or analysed until the learner actually says one.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Turn as TurnRow
from app.db.models import User
from app.domain.personas import persona_for
from app.domain.setup import load_setup
from app.providers.errors import ProviderError
from app.providers.protocols import AnalysisModel
from app.providers.types import SuggestionInput
from app.schemas.dictionary import Ruby
from app.schemas.turns import SuggestedLine, Suggestions
from app.services.errors import DomainError
from app.services.turns import SessionNotActive, current_revision, heard_text
from app.text.tokens import words

CONTEXT_TURNS = 6


class SuggestionsUnavailable(DomainError):
    code = "suggestions_unavailable"
    status_code = 503


async def recent_lines(
    db: AsyncSession, session_id: uuid.UUID, limit: int = CONTEXT_TURNS
) -> tuple[str, ...]:
    """The last turns as the learner had them, "Learner: …" / "Partner: …", oldest first."""
    rows = await db.scalars(
        select(TurnRow)
        .where(TurnRow.session_id == session_id)
        .order_by(TurnRow.sequence_no.desc())
        .limit(limit)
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


def _ruby(text: str) -> list[Ruby]:
    return [Ruby(text=r.text, reading=r.reading) for w in words(text) for r in w.ruby]


async def suggest(
    db: AsyncSession, owner: User, session_id: uuid.UUID, model: AnalysisModel, *, want_to_say: str | None
) -> Suggestions:
    from app.services.sessions import _load

    session = await _load(db, owner, session_id)
    if session.status != "active":
        raise SessionNotActive(f"session is {session.status}")
    setup = load_setup(session.setup)
    persona = persona_for(session.scenario, session.id, setup)
    context = SuggestionInput(
        partner=f"{persona.name}, {persona.described or persona.who}",
        scenario=session.scenario,
        target_register=session.register,
        skill_level=session.skill_level,
        turns=await recent_lines(db, session.id),
        situation=setup.situation if setup else None,
        want_to_say=want_to_say,
    )
    await db.commit()  # nothing held while the model writes
    try:
        output = await model.suggest(context)
    except ProviderError as exc:
        raise SuggestionsUnavailable("no suggestions could be made; try again") from exc
    return Suggestions(
        items=[SuggestedLine(ja=s.ja, en=s.en, ruby=_ruby(s.ja)) for s in output.items],
        model_id=output.model_id,
        prompt_version=output.prompt_version,
    )
