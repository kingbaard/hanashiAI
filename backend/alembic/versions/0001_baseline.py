"""Baseline revision (intentionally empty).

Domain tables (users, sessions, turns, jobs, ...) arrive with the milestones
that use them (M1+), together with their models, schemas and tests.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-02
"""

from collections.abc import Sequence

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Establishes the migration chain only. gen_random_uuid() is built into
    # PostgreSQL >= 13, so no extension is required for UUID primary keys.
    pass


def downgrade() -> None:
    pass
