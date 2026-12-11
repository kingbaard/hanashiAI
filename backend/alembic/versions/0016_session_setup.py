"""The learner's description of the situation and partner (ADR 017).

Revision ID: 0016_session_setup
Revises: 0015_answered_revision
Create Date: 2026-12-10 20:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016_session_setup"
down_revision: str | None = "0015_answered_revision"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("setup", postgresql.JSONB(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("sessions", "setup")
