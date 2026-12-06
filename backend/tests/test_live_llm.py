"""Opt-in smoke test against a real OpenAI-compatible server (ADR 003). Never runs in CI.

    LIVE_LLM_BASE_URL=http://127.0.0.1:11434/v1 LIVE_LLM_MODEL=qwen2.5:7b-instruct \\
        uv run pytest tests/test_live_llm.py -m live_llm -s
"""

import os
import re

import pytest

from app.providers.openai_compatible import OpenAICompatibleConversationModel
from app.providers.types import ConversationContext

BASE_URL = os.environ.get("LIVE_LLM_BASE_URL")
pytestmark = [
    pytest.mark.live_llm,
    pytest.mark.skipif(not BASE_URL, reason="set LIVE_LLM_BASE_URL to run against a real model"),
]
JAPANESE = re.compile(r"[぀-ヿ一-鿿]")


async def test_live_reply_is_japanese() -> None:
    model = OpenAICompatibleConversationModel(
        base_url=BASE_URL or "",
        model_id=os.environ.get("LIVE_LLM_MODEL", "qwen2.5:7b-instruct"),
        api_key=os.environ.get("LIVE_LLM_API_KEY"),
        timeout_seconds=60,
        max_tokens=150,
        temperature=0.7,
    )
    try:
        reply = await model.generate(
            ConversationContext(
                scenario="restaurant",
                target_register="polite",
                skill_level="beginner",
                learner_text="すみません、メニューをください。",
                learner_text_source="confirmed",
            )
        )
    finally:
        await model.aclose()
    print(f"\n[{reply.model_id}] {reply.text}  usage={reply.usage}")
    assert JAPANESE.search(reply.text)
