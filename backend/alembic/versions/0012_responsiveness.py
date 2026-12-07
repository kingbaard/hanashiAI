"""Responsiveness: did the reply answer the partner's question (ADR 008).

Revision ID: 0012_responsiveness
Revises: 0011_session_titles
Create Date: 2026-12-07 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_responsiveness"
down_revision: str | None = "0011_session_titles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD = "category IN ('grammar', 'naturalness', 'register', 'loanword_usage')"
NEW = "category IN ('grammar', 'naturalness', 'register', 'loanword_usage', 'responsiveness')"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_feedback_items_category"), "feedback_items", type_="check")
    op.create_check_constraint(op.f("ck_feedback_items_category"), "feedback_items", NEW)
    op.add_column("feedback_items", sa.Column("partner_question", sa.Text(), nullable=True))


def downgrade() -> None:
    op.execute("DELETE FROM feedback_items WHERE category = 'responsiveness'")
    op.drop_column("feedback_items", "partner_question")
    op.drop_constraint(op.f("ck_feedback_items_category"), "feedback_items", type_="check")
    op.create_check_constraint(op.f("ck_feedback_items_category"), "feedback_items", OLD)
