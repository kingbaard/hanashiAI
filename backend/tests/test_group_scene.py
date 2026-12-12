"""Group scenes (ADR 027, experimental): the learner's friend joins, in a voice of their own."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from app.domain.group import Cast, Voices, parts
from app.domain.personas import companion_for, persona_for
from app.domain.setup import SessionSetup
from app.prompts.conversation import system_prompt
from app.providers.fake import FakeConversationModel, FakeSpeechSynthesizer
from app.providers.types import ConversationContext, ConversationReply, SynthesizedAudio
from app.providers.types import ConversationContext as Context
from tests.conftest import drain
from tests.test_analysis import _say, with_providers

SID = uuid.UUID(int=11)
CAST = Cast("1", {"由美": "1", "健太": "2"})


def test_each_line_goes_to_its_speaker() -> None:
    assert CAST.split("健太：いいね。") == ("健太", "いいね。")
    assert CAST.split("健太くん: いいね。") == ("健太", "いいね。")
    assert CAST.split("アレックス：やあ。") == (None, "アレックス：やあ。")  # not in the cast
    follow = Voices(CAST)
    assert follow.next("いらっしゃい。") == ("1", "いらっしゃい。")  # no name yet: the partner
    assert follow.next("健太：おっ、いいね。") == ("2", "おっ、いいね。")
    assert follow.next("ドライブ行こう。") == ("2", "ドライブ行こう。")  # still 健太
    assert follow.next("由美：うん！") == ("1", "うん！")
    assert parts("由美：海？\n\n健太：いいね。", CAST) == [("1", "海？"), ("2", "いいね。")]
    assert Cast("1").split("健太：いいね。") == (None, "健太：いいね。")  # not a group scene


def test_the_friend_is_another_person_and_the_model_writes_both() -> None:
    partner = persona_for("free_conversation", SID)
    friend = companion_for(SID, partner)
    assert friend.name != partner.name and companion_for(SID, partner) == friend
    context = ConversationContext(
        scenario="restaurant",
        target_register="polite",
        skill_level="beginner",
        learner_text="二人です。",
        learner_text_source="confirmed",
        persona=persona_for("restaurant", SID),
        companion=friend,
    )
    prompt = system_prompt(context)
    assert f"「{friend.name}：…」" in prompt and "came along with them" in prompt
    assert "Group scene" not in system_prompt(context.model_copy(update={"companion": None}))


class Duo(FakeConversationModel):
    async def generate(self, context: Context) -> ConversationReply:
        reply = await super().generate(context)
        friend = context.companion
        assert friend is not None and context.persona is not None
        text = f"{context.persona.name}：いいですね。\n{friend.name}：行こう行こう！"
        return reply.model_copy(update={"text": text})


class Voiced(FakeSpeechSynthesizer):
    def __init__(self) -> None:
        super().__init__("voiced")
        self.said: list[tuple[str, str]] = []

    async def synthesize(self, text: str, *, voice: str) -> SynthesizedAudio:
        self.said.append((voice, text))
        return await super().synthesize(text, voice=voice)


@pytest.mark.db
async def test_a_group_reply_is_spoken_in_two_voices(api: httpx.AsyncClient, job_ctx: Any) -> None:
    r = await api.post(
        "/api/v1/sessions",
        json={"scenario": "free_conversation", "register": "casual", "setup": {"group": True}},
    )
    assert r.status_code == 201 and r.json()["setup"]["group"] is True
    sid = r.json()["id"]
    tts = Voiced()
    ctx = with_providers(job_ctx, conversation=Duo("duo"), tts=tts)
    await _say(api, sid, "海に行かない？")
    await drain(ctx, "voice")
    voices = [v for v, _ in tts.said]
    assert [text for _, text in tts.said] == ["いいですね。", "行こう行こう！"]  # names are not read
    assert len(set(voices)) == 2
    turns = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert turns[-1]["text"].endswith("行こう行こう！") and turns[-1]["audio"]["status"] == "ready"


def test_setup_without_a_group_is_unchanged() -> None:
    assert SessionSetup().group is None and SessionSetup(group=False).group is False
