"""The learner may choose a partner that thinks before replying (ADR 038).

Revision ID: 0025_partner_thinks
Revises: 0024_story_reviews
Create Date: 2026-12-15 01:30:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0025_partner_thinks"
down_revision: str | None = "0024_story_reviews"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "profiles",
        sa.Column("partner_thinks", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("profiles", "partner_thinks")
