"""An English translation of an AI reply, made when the learner asks (ADR 028).

Revision ID: 0019_reply_translation
Revises: 0018_partner_voice
Create Date: 2026-12-11 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0019_reply_translation"
down_revision: str | None = "0018_partner_voice"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("turns", sa.Column("ai_translation", postgresql.JSONB(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("turns", "ai_translation")
