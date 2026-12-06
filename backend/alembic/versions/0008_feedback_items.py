"""M6: verified feedback items of reply analyses; dictionary release per run (TDD §4.1, §6).

Revision ID: 0008_feedback_items
Revises: 0007_analysis_runs
Create Date: 2026-12-05 22:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008_feedback_items"
down_revision: str | None = "0007_analysis_runs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("analysis_runs", sa.Column("dictionary_version", sa.String(length=64), nullable=True))
    op.create_table(
        "feedback_items",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("analysis_run_id", sa.UUID(), nullable=False),
        sa.Column("source_turn_id", sa.UUID(), nullable=False),
        sa.Column("revision_no", sa.Integer(), nullable=False),
        sa.Column("item_key", sa.String(length=64), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("disposition", sa.String(length=16), nullable=False),
        sa.Column("verification_state", sa.String(length=16), nullable=False),
        sa.Column("start_cp", sa.Integer(), nullable=True),
        sa.Column("end_cp", sa.Integer(), nullable=True),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("lexical_kind", sa.String(length=32), nullable=True),
        sa.Column("usage_status", sa.String(length=32), nullable=True),
        sa.Column(
            "dictionary_refs",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("verification_note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "category IN ('grammar', 'naturalness', 'register', 'loanword_usage')",
            name=op.f("ck_feedback_items_category"),
        ),
        sa.CheckConstraint(
            "disposition IN ('correct', 'correction', 'suggestion', 'uncertain')",
            name=op.f("ck_feedback_items_disposition"),
        ),
        sa.CheckConstraint(
            "verification_state IN ('accepted', 'abstained', 'disputed')",
            name=op.f("ck_feedback_items_verification_state"),
        ),
        sa.CheckConstraint(
            "(start_cp IS NULL) = (end_cp IS NULL) "
            "AND (start_cp IS NULL OR (start_cp >= 0 AND start_cp < end_cp))",
            name=op.f("ck_feedback_items_span"),
        ),
        sa.CheckConstraint(
            "lexical_kind IS NULL OR lexical_kind IN "
            "('established_loanword', 'wasei_eigo', 'false_friend', 'code_switch', 'other')",
            name=op.f("ck_feedback_items_lexical_kind"),
        ),
        sa.CheckConstraint(
            "usage_status IS NULL OR usage_status IN "
            "('appropriate', 'context_limited', 'meaning_mismatch', 'uncertain')",
            name=op.f("ck_feedback_items_usage_status"),
        ),
        sa.ForeignKeyConstraint(
            ["analysis_run_id"],
            ["analysis_runs.id"],
            name=op.f("fk_feedback_items_analysis_run_id_analysis_runs"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_turn_id"],
            ["turns.id"],
            name=op.f("fk_feedback_items_source_turn_id_turns"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_feedback_items")),
        sa.UniqueConstraint("analysis_run_id", "item_key", name=op.f("uq_feedback_items_analysis_run_id")),
    )
    op.create_index(
        op.f("ix_feedback_items_analysis_run_id"), "feedback_items", ["analysis_run_id"], unique=False
    )
    op.create_index(
        "ix_feedback_items_turn_category", "feedback_items", ["source_turn_id", "category"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_feedback_items_turn_category", table_name="feedback_items")
    op.drop_index(op.f("ix_feedback_items_analysis_run_id"), table_name="feedback_items")
    op.drop_table("feedback_items")
    op.drop_column("analysis_runs", "dictionary_version")
