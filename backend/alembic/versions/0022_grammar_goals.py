"""Grammar goals for a session, and reviews counted from conversation (ADR 035).

Revision ID: 0022_grammar_goals
Revises: 0021_study_drills
Create Date: 2026-12-11 23:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0022_grammar_goals"
down_revision: str | None = "0021_study_drills"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "sessions",
        sa.Column("grammar_goals", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
    )
    op.add_column("study_reviews", sa.Column("source", sa.String(16), server_default="study", nullable=False))
    op.add_column(
        "study_reviews",
        sa.Column(
            "session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("sessions.id", ondelete="SET NULL")
        ),
    )
    op.create_check_constraint(
        op.f("ck_study_reviews_source"), "study_reviews", "source IN ('study', 'conversation')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_study_reviews_source"), "study_reviews", type_="check")
    op.drop_column("study_reviews", "session_id")
    op.drop_column("study_reviews", "source")
    op.drop_column("sessions", "grammar_goals")
