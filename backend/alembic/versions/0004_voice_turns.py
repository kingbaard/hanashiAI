"""M3: voice turns (audio, pipeline stage, stage errors, ASR/TTS provenance).

Revision ID: 0004_voice_turns
Revises: 0003_turn_pipeline
Create Date: 2026-12-02 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_voice_turns"
down_revision: str | None = "0003_turn_pipeline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS: list[tuple[str, sa.types.TypeEngine[object]]] = [
    ("audio_mime", sa.String(length=32)),
    ("audio_duration_ms", sa.Integer()),
    ("asr_provider", sa.String(length=64)),
    ("asr_model_id", sa.String(length=200)),
    ("stage", sa.String(length=16)),
    ("error_stage", sa.String(length=16)),
    ("ai_audio_status", sa.String(length=16)),
    ("ai_audio_mime", sa.String(length=32)),
    ("ai_audio_error_code", sa.String(length=64)),
    ("tts_provider", sa.String(length=64)),
    ("tts_model_id", sa.String(length=200)),
    ("tts_voice", sa.String(length=64)),
    ("tts_voice_label", sa.String(length=200)),
    ("tts_credit", sa.String(length=200)),
]
CHECKS = {
    "ck_turns_stage": "stage IS NULL OR stage IN ('transcribing', 'replying')",
    "ck_turns_error_stage": "error_stage IS NULL OR error_stage IN ('asr', 'conversation', 'tts')",
    "ck_turns_ai_audio_status": (
        "ai_audio_status IS NULL OR ai_audio_status IN ('pending', 'ready', 'failed')"
    ),
    "ck_turns_voice_has_audio": "input_mode IS DISTINCT FROM 'voice' OR audio_key IS NOT NULL",
}


def upgrade() -> None:
    for name, type_ in COLUMNS:
        op.add_column("turns", sa.Column(name, type_, nullable=True))
    for name, condition in CHECKS.items():
        op.create_check_constraint(op.f(name), "turns", condition)
    # M2 replies were generated without audio; mark them so the API does not wait for TTS.
    op.execute(
        "UPDATE turns SET ai_audio_status = 'failed', ai_audio_error_code = 'not_generated' "
        "WHERE speaker = 'assistant' AND ai_audio_status IS NULL"
    )


def downgrade() -> None:
    for name in reversed(list(CHECKS)):
        op.drop_constraint(op.f(name), "turns", type_="check")
    for name, _ in reversed(COLUMNS):
        op.drop_column("turns", name)
