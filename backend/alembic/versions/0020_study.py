"""Study lists, items with FSRS cards, review history and post-session suggestions (ADR 032).

Revision ID: 0020_study
Revises: 0019_reply_translation
Create Date: 2026-12-11 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0020_study"
down_revision: str | None = "0019_reply_translation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_NOW = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "study_lists",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("owner_user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.CheckConstraint("kind IN ('vocabulary', 'grammar')", name="kind"),
        sa.UniqueConstraint("owner_user_id", "kind", "name"),
    )
    op.create_index("ix_study_lists_owner_user_id", "study_lists", ["owner_user_id"])
    op.create_table(
        "study_items",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("owner_user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("list_id", _UUID, sa.ForeignKey("study_lists.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False, server_default="vocabulary"),
        sa.Column("entry_id", sa.String(64), nullable=False),
        sa.Column("sense_index", sa.Integer, nullable=False),
        sa.Column("expression", sa.Text, nullable=False),
        sa.Column("reading", sa.Text, nullable=False),
        sa.Column("meaning", sa.Text, nullable=False),
        sa.Column("dictionary_version", sa.String(64), nullable=False),
        sa.Column("note", sa.Text),
        sa.Column("source_session_id", _UUID, sa.ForeignKey("sessions.id", ondelete="SET NULL")),
        sa.Column("source_turn_id", _UUID, sa.ForeignKey("turns.id", ondelete="SET NULL")),
        sa.Column("source_sentence", sa.Text),
        sa.Column("card", postgresql.JSONB, nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviews", sa.Integer, nullable=False, server_default="0"),
        sa.Column("lapses", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.CheckConstraint("kind IN ('vocabulary', 'grammar')", name="kind"),
        sa.UniqueConstraint("list_id", "entry_id", "sense_index"),
    )
    op.create_index("ix_study_items_list_id", "study_items", ["list_id"])
    op.create_index("ix_study_items_owner_due", "study_items", ["owner_user_id", "due_at"])
    op.create_table(
        "study_reviews",
        sa.Column("id", _UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("owner_user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_id", _UUID, sa.ForeignKey("study_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("client_review_id", _UUID, nullable=False),
        sa.Column("rating", sa.String(8), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("due_after", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("rating IN ('again', 'hard', 'good', 'easy')", name="rating"),
        sa.UniqueConstraint("owner_user_id", "client_review_id"),
    )
    op.create_index("ix_study_reviews_item_id", "study_reviews", ["item_id"])
    op.create_table(
        "study_suggestions",
        sa.Column("session_id", _UUID, sa.ForeignKey("sessions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("owner_user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("state", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("items", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("provider", sa.String(64)),
        sa.Column("model_id", sa.String(200)),
        sa.Column("prompt_version", sa.String(64)),
        sa.Column("dropped", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=_NOW, nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("state IN ('pending', 'ready', 'failed')", name="state"),
    )


def downgrade() -> None:
    op.drop_table("study_suggestions")
    op.drop_index("ix_study_reviews_item_id", "study_reviews")
    op.drop_table("study_reviews")
    op.drop_index("ix_study_items_owner_due", "study_items")
    op.drop_index("ix_study_items_list_id", "study_items")
    op.drop_table("study_items")
    op.drop_index("ix_study_lists_owner_user_id", "study_lists")
    op.drop_table("study_lists")
