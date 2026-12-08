"""Session objectives (ADR 011).

Revision ID: 0014_session_objectives
Revises: 0013_scene_states
Create Date: 2026-12-08 00:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014_session_objectives"
down_revision: str | None = "0013_scene_states"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "session_objectives",
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("state", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("source", sa.String(length=16), nullable=True),
        sa.Column(
            "items",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=64), nullable=True),
        sa.Column("model_id", sa.String(length=200), nullable=True),
        sa.Column("prompt_version", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("state IN ('pending', 'ready')", name=op.f("ck_session_objectives_state")),
        sa.CheckConstraint("source IN ('model', 'template')", name=op.f("ck_session_objectives_source")),
        sa.CheckConstraint(
            "(state = 'ready') = (source IS NOT NULL)", name=op.f("ck_session_objectives_ready_source")
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["sessions.id"],
            name=op.f("fk_session_objectives_session_id_sessions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("session_id", name=op.f("pk_session_objectives")),
    )


def downgrade() -> None:
    op.drop_table("session_objectives")
    op.execute("DELETE FROM jobs WHERE kind = 'generate_objectives'")
