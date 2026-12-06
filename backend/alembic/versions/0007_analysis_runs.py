"""M4: analysis runs tied to an exact transcript revision (TDD §4.1–4.3).

Revision ID: 0007_analysis_runs
Revises: 0006_reply_interruption
Create Date: 2026-12-05 10:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_analysis_runs"
down_revision: str | None = "0006_reply_interruption"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "analysis_runs",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("turn_id", sa.UUID(), nullable=True),
        sa.Column("revision_no", sa.Integer(), nullable=True),
        sa.Column("model_role", sa.String(length=32), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("model_id", sa.String(length=200), nullable=False),
        sa.Column("prompt_version", sa.String(length=64), nullable=True),
        sa.Column("schema_version", sa.String(length=64), nullable=True),
        sa.Column("state", sa.String(length=16), nullable=False),
        sa.Column("result_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("scope IN ('turn', 'session')", name=op.f("ck_analysis_runs_scope")),
        sa.CheckConstraint(
            "state IN ('completed', 'failed', 'superseded')", name=op.f("ck_analysis_runs_state")
        ),
        sa.CheckConstraint(
            "(scope = 'turn') = (turn_id IS NOT NULL AND revision_no IS NOT NULL)",
            name=op.f("ck_analysis_runs_turn_target"),
        ),
        sa.CheckConstraint(
            "(state = 'completed') = (result_json IS NOT NULL)", name=op.f("ck_analysis_runs_result")
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["sessions.id"],
            name=op.f("fk_analysis_runs_session_id_sessions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["turn_id"], ["turns.id"], name=op.f("fk_analysis_runs_turn_id_turns"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_analysis_runs")),
    )
    # One run per transcript revision and role: a retried job cannot store a second result.
    op.create_index(
        "uq_analysis_runs_turn_revision_role",
        "analysis_runs",
        ["turn_id", "revision_no", "model_role"],
        unique=True,
        postgresql_where=sa.text("scope = 'turn'"),
    )
    op.create_index("ix_analysis_runs_session", "analysis_runs", ["session_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_analysis_runs_session", table_name="analysis_runs")
    op.drop_index("uq_analysis_runs_turn_revision_role", table_name="analysis_runs")
    op.drop_table("analysis_runs")
