"""AI-generated conversation titles for the session list.

Revision ID: 0011_session_titles
Revises: 0010_session_speaking_style
Create Date: 2026-12-07 19:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011_session_titles"
down_revision: str | None = "0010_session_speaking_style"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("title", sa.String(length=120), nullable=True))
    op.add_column("sessions", sa.Column("title_provider", sa.String(length=64), nullable=True))
    op.add_column("sessions", sa.Column("title_model_id", sa.String(length=200), nullable=True))
    op.add_column("sessions", sa.Column("title_prompt_version", sa.String(length=64), nullable=True))
    op.add_column("sessions", sa.Column("title_generated_at", sa.DateTime(timezone=True), nullable=True))
    # How many turns the title was made from: an older (shorter) job never replaces a newer title.
    op.add_column("sessions", sa.Column("title_source_turns", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_sessions_title_provenance"),
        "sessions",
        "(title IS NULL) = (title_provider IS NULL) AND (title IS NULL) = (title_model_id IS NULL) "
        "AND (title IS NULL) = (title_generated_at IS NULL) "
        "AND (title IS NULL) = (title_source_turns IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_sessions_title_provenance"), "sessions", type_="check")
    for column in (
        "title_source_turns",
        "title_generated_at",
        "title_prompt_version",
        "title_model_id",
        "title_provider",
        "title",
    ):
        op.drop_column("sessions", column)
