"""Grammar exercises and the learner's answers (ADR 033).

Revision ID: 0021_study_drills
Revises: 0020_study
Create Date: 2026-12-11 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0021_study_drills"
down_revision: str | None = "0020_study"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    op.create_table(
        "study_drills",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("owner_user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_id", _UUID, sa.ForeignKey("study_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("point_id", sa.String(64), nullable=False),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("translation", sa.Text(), nullable=False),
        sa.Column("hint", sa.Text(), nullable=False),
        sa.Column("answers", postgresql.JSONB(), nullable=False),
        sa.Column("checked_by_detector", sa.Boolean(), nullable=False),
        sa.Column("provider", sa.String(64), nullable=False),
        sa.Column("model_id", sa.String(128), nullable=False),
        sa.Column("prompt_version", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("learner_answer", sa.Text()),
        sa.Column("verdict", sa.String(16)),
        sa.Column("verdict_source", sa.String(8)),
        sa.Column("feedback", sa.Text()),
        sa.Column("corrected", sa.Text()),
        sa.Column("judge_model_id", sa.String(128)),
        sa.Column("judge_prompt_version", sa.String(64)),
        sa.Column("answered_at", sa.DateTime(timezone=True)),
        sa.Column("learner_verdict", sa.String(16)),
        sa.CheckConstraint("kind IN ('fill_blank', 'use_pattern')", name="kind"),
        sa.CheckConstraint(
            "verdict IS NULL OR verdict IN ('correct', 'incorrect', 'unsure')", name="verdict"
        ),
        sa.CheckConstraint(
            "verdict_source IS NULL OR verdict_source IN ('exact', 'model')", name="verdict_source"
        ),
        sa.CheckConstraint(
            "learner_verdict IS NULL OR learner_verdict IN ('correct', 'incorrect')", name="learner_verdict"
        ),
    )
    op.create_index("ix_study_drills_item_id", "study_drills", ["item_id"])


def downgrade() -> None:
    op.drop_index("ix_study_drills_item_id", table_name="study_drills")
    op.drop_table("study_drills")
