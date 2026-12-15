"""Story reviews after a storytelling session (ADR 036).

Revision ID: 0024_story_reviews
Revises: 0023_partner_reactions
Create Date: 2026-12-14 23:40:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0024_story_reviews"
down_revision: str | None = "0023_partner_reactions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "story_reviews",
        sa.Column("session_id", _UUID, sa.ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("owner_user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("story", sa.Text()),
        sa.Column("polished", sa.Text()),
        sa.Column("tips", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("dropped", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("provider", sa.String(64)),
        sa.Column("model_id", sa.String(200)),
        sa.Column("prompt_version", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("state IN ('pending', 'ready', 'failed', 'too_short')", name="state"),
    )


def downgrade() -> None:
    op.drop_table("story_reviews")
