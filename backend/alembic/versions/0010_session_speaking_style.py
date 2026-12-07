"""Speaking style of the AI partner per session (ADR 007).

Revision ID: 0010_session_speaking_style
Revises: 0009_session_summaries_deletion
Create Date: 2026-12-06 23:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_session_speaking_style"
down_revision: str | None = "0009_session_summaries_deletion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Existing sessions were all spoken by the base model: "standard".
    op.add_column(
        "sessions",
        sa.Column("speaking_style", sa.String(length=32), server_default="standard", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("sessions", "speaking_style")
