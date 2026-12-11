"""The voice matched to the partner and the one the learner chose (ADR 019).

Both null for sessions from before: they keep the configured voice.

Revision ID: 0018_partner_voice
Revises: 0017_partner_opening
Create Date: 2026-12-10 22:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018_partner_voice"
down_revision: str | None = "0017_partner_opening"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("sessions", sa.Column("voice", sa.String(64), nullable=True))
    op.add_column("sessions", sa.Column("voice_casting", postgresql.JSONB(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("sessions", "voice_casting")
    op.drop_column("sessions", "voice")
