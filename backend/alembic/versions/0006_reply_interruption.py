"""ADR 005 slice 3: barge-in (the learner interrupted a reply; how much of it was heard).

Revision ID: 0006_reply_interruption
Revises: 0005_reply_chunks
Create Date: 2026-12-04 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_reply_interruption"
down_revision: str | None = "0005_reply_chunks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("turns", sa.Column("ai_interrupted_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("turns", sa.Column("ai_heard_chunks", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_turns_ai_heard_chunks"), "turns", "ai_heard_chunks IS NULL OR ai_heard_chunks >= 0"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_turns_ai_heard_chunks"), "turns", type_="check")
    op.drop_column("turns", "ai_heard_chunks")
    op.drop_column("turns", "ai_interrupted_at")
