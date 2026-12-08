"""Scene manager: scene states per session and the scene job lane (ADR 009).

Revision ID: 0013_scene_states
Revises: 0012_responsiveness
Create Date: 2026-12-07 22:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_scene_states"
down_revision: str | None = "0012_responsiveness"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_jobs_lane"), "jobs", type_="check")
    op.create_check_constraint(op.f("ck_jobs_lane"), "jobs", "lane IN ('voice', 'analysis', 'scene')")
    op.create_table(
        "scene_states",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("source_turn_id", sa.UUID(), nullable=True),
        sa.Column("state", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "calls",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=64), nullable=True),
        sa.Column("model_id", sa.String(length=200), nullable=True),
        sa.Column("prompt_version", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("version >= 0", name=op.f("ck_scene_states_version")),
        sa.CheckConstraint("(version = 0) = (source_turn_id IS NULL)", name=op.f("ck_scene_states_source")),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["sessions.id"],
            name=op.f("fk_scene_states_session_id_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_turn_id"],
            ["turns.id"],
            name=op.f("fk_scene_states_source_turn_id_turns"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scene_states")),
        sa.UniqueConstraint("session_id", "version", name="uq_scene_states_session_version"),
        sa.UniqueConstraint("session_id", "source_turn_id", name="uq_scene_states_session_source_turn"),
    )
    op.create_index(op.f("ix_scene_states_session_id"), "scene_states", ["session_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_scene_states_session_id"), table_name="scene_states")
    op.drop_table("scene_states")
    op.execute("DELETE FROM jobs WHERE lane = 'scene'")
    op.drop_constraint(op.f("ck_jobs_lane"), "jobs", type_="check")
    op.create_check_constraint(op.f("ck_jobs_lane"), "jobs", "lane IN ('voice', 'analysis')")
