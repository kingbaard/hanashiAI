"""Which transcript revision an AI reply answered (ADR 016).

Revision ID: 0015_answered_revision
Revises: 0014_session_objectives
Create Date: 2026-12-10 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0015_answered_revision"
down_revision: str | None = "0014_session_objectives"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("turns", sa.Column("ai_answered_revision_no", sa.Integer(), nullable=True))
    # Earlier replies answered the newest revision that existed when they were started.
    op.execute(
        """
        UPDATE turns reply SET ai_answered_revision_no = (
            SELECT max(r.revision_no) FROM transcript_revisions r
            WHERE r.turn_id = reply.in_reply_to_turn_id AND r.created_at <= reply.created_at
        )
        WHERE reply.speaker = 'assistant'
        """
    )


def downgrade() -> None:
    op.drop_column("turns", "ai_answered_revision_no")
