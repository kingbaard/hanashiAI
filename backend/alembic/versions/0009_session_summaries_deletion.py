"""M8: session summaries keyed by source snapshot; session deletion outbox (TDD §4.1, §6.3, §9).

Revision ID: 0009_session_summaries_deletion
Revises: 0008_feedback_items
Create Date: 2026-12-06 18:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_session_summaries_deletion"
down_revision: str | None = "0008_feedback_items"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("analysis_runs", sa.Column("source_snapshot_hash", sa.String(length=64), nullable=True))
    # No session-scope runs existed before M8, so the constraint holds for existing rows.
    op.create_check_constraint(
        op.f("ck_analysis_runs_snapshot"),
        "analysis_runs",
        "(scope = 'session') = (source_snapshot_hash IS NOT NULL)",
    )
    op.create_index(
        "ix_analysis_runs_session_snapshot",
        "analysis_runs",
        ["session_id", "model_role", "source_snapshot_hash"],
        unique=False,
        postgresql_where=sa.text("scope = 'session'"),
    )

    op.add_column("sessions", sa.Column("deletion_requested_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "sessions",
        sa.Column(
            "purge_audio_keys",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
    )
    # Nothing could be marked ``deleting`` before M8 (no endpoint did it).
    op.create_check_constraint(
        op.f("ck_sessions_deletion_requested_at"),
        "sessions",
        "(status = 'deleting') = (deletion_requested_at IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_sessions_deletion_requested_at"), "sessions", type_="check")
    op.drop_column("sessions", "purge_audio_keys")
    op.drop_column("sessions", "deletion_requested_at")
    op.drop_index(
        "ix_analysis_runs_session_snapshot",
        table_name="analysis_runs",
        postgresql_where=sa.text("scope = 'session'"),
    )
    op.drop_constraint(op.f("ck_analysis_runs_snapshot"), "analysis_runs", type_="check")
    op.drop_column("analysis_runs", "source_snapshot_hash")
