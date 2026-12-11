"""The partner may speak first: an assistant turn that answers nothing (ADR 018).

Only as a session's first turn; ``(session_id, sequence_no)`` is unique, so at most one.
A downgrade fails while such turns exist, rather than deleting them.

Revision ID: 0017_partner_opening
Revises: 0016_session_setup
Create Date: 2026-12-10 21:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0017_partner_opening"
down_revision: str | None = "0016_session_setup"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NAME = "ck_turns_assistant_reply_link"


def upgrade() -> None:
    op.drop_constraint(op.f(NAME), "turns", type_="check")
    op.create_check_constraint(
        op.f(NAME),
        "turns",
        "CASE WHEN speaker = 'assistant' THEN in_reply_to_turn_id IS NOT NULL OR sequence_no = 1 "
        "ELSE in_reply_to_turn_id IS NULL END",
    )


def downgrade() -> None:
    op.drop_constraint(op.f(NAME), "turns", type_="check")
    op.create_check_constraint(
        op.f(NAME), "turns", "(speaker = 'assistant') = (in_reply_to_turn_id IS NOT NULL)"
    )
