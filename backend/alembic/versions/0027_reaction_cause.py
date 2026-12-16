"""What a partner reaction answered, so it can be made again the same way (ADR 046).

Revision ID: 0027_reaction_cause
Revises: 0026_memory_items
Create Date: 2026-12-15 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_reaction_cause"
down_revision: str | None = "0026_memory_items"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("turns", sa.Column("reaction_cause", sa.String(16), nullable=True))
    op.create_check_constraint(
        op.f("ck_turns_reaction_cause"),
        "turns",
        "reaction_cause IS NULL OR (reaction AND reaction_cause IN ('action', 'response', 'poke'))",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_turns_reaction_cause"), "turns", type_="check")
    op.drop_column("turns", "reaction_cause")
