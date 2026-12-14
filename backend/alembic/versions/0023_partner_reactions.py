"""A partner line of its own after the learner's /do (ADR 034).

Revision ID: 0023_partner_reactions
Revises: 0022_grammar_goals
Create Date: 2026-12-14 22:50:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0023_partner_reactions"
down_revision: str | None = "0022_grammar_goals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NAME = "ck_turns_assistant_reply_link"
_BEFORE = (
    "CASE WHEN speaker = 'assistant' THEN in_reply_to_turn_id IS NOT NULL OR sequence_no = 1 "
    "ELSE in_reply_to_turn_id IS NULL END"
)
_AFTER = (
    "CASE WHEN speaker = 'assistant' THEN in_reply_to_turn_id IS NOT NULL OR sequence_no = 1 OR reaction "
    "ELSE in_reply_to_turn_id IS NULL AND NOT reaction END"
)


def upgrade() -> None:
    op.add_column("turns", sa.Column("reaction", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.drop_constraint(op.f(NAME), "turns", type_="check")
    op.create_check_constraint(op.f(NAME), "turns", _AFTER)


def downgrade() -> None:
    op.execute("DELETE FROM turns WHERE reaction")
    op.drop_constraint(op.f(NAME), "turns", type_="check")
    op.create_check_constraint(op.f(NAME), "turns", _BEFORE)
    op.drop_column("turns", "reaction")
