"""Two partners speak in turns of their own (ADR 049): who said a line, and lines that answer the
other partner.

Revision ID: 0029_separate_partners
Revises: 0028_friend_voice
Create Date: 2026-12-16 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029_separate_partners"
down_revision: str | None = "0028_friend_voice"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD = "reaction_cause IS NULL OR (reaction AND reaction_cause IN ('action', 'response', 'poke'))"
_NEW = "reaction_cause IS NULL OR (reaction AND reaction_cause IN ('action', 'response', 'poke', 'partner'))"


def upgrade() -> None:
    op.add_column("turns", sa.Column("by_second", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.drop_constraint(op.f("ck_turns_reaction_cause"), "turns", type_="check")
    op.create_check_constraint(op.f("ck_turns_reaction_cause"), "turns", _NEW)


def downgrade() -> None:
    op.execute("DELETE FROM turns WHERE reaction_cause = 'partner'")
    op.drop_constraint(op.f("ck_turns_reaction_cause"), "turns", type_="check")
    op.create_check_constraint(op.f("ck_turns_reaction_cause"), "turns", _OLD)
    op.drop_column("turns", "by_second")
