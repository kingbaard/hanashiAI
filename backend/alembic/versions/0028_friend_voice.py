"""The voice the learner chose for the second partner of a group scene (ADR 048).

Revision ID: 0028_friend_voice
Revises: 0027_reaction_cause
Create Date: 2026-12-15 22:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0028_friend_voice"
down_revision: str | None = "0027_reaction_cause"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("friend_voice", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("sessions", "friend_voice")
