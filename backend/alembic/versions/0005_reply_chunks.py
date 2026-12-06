"""ADR 005 slice 2: streamed reply sentences (text + audio per chunk).

Revision ID: 0005_reply_chunks
Revises: 0004_voice_turns
Create Date: 2026-12-04 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_reply_chunks"
down_revision: str | None = "0004_voice_turns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "reply_chunks",
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("turn_id", sa.UUID(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("audio_status", sa.String(length=16), nullable=False),
        sa.Column("audio_key", sa.Text(), nullable=True),
        sa.Column("audio_mime", sa.String(length=32), nullable=True),
        sa.Column("audio_duration_ms", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("seq >= 0", name=op.f("ck_reply_chunks_seq")),
        sa.CheckConstraint(
            "audio_status IN ('pending', 'ready', 'failed')", name=op.f("ck_reply_chunks_audio_status")
        ),
        sa.CheckConstraint(
            "audio_status <> 'ready' OR audio_key IS NOT NULL", name=op.f("ck_reply_chunks_ready_has_audio")
        ),
        sa.ForeignKeyConstraint(
            ["turn_id"], ["turns.id"], name=op.f("fk_reply_chunks_turn_id_turns"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reply_chunks")),
        sa.UniqueConstraint("turn_id", "seq", name=op.f("uq_reply_chunks_turn_id")),
    )


def downgrade() -> None:
    op.drop_table("reply_chunks")
