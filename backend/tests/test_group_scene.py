"""Group scenes (ADR 027, experimental): the learner's friend joins, in a voice of their own."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest

from app.domain.group import Cast, Voices, parts
from app.domain.personas import companion_for, persona_for
from app.domain.setup import SessionSetup
from app.prompts.conversation import build_messages, chime_note, own_line, system_prompt
from app.providers.fake import FakeConversationModel, FakeSpeechSynthesizer
from app.providers.types import ConversationContext, ConversationReply, ConversationTurn, SynthesizedAudio
from app.providers.types import ConversationContext as Context
from app.services.turns import as_speaker, second_speaks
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


def _group(**update: Any) -> ConversationContext:
    partner = persona_for("restaurant", SID)
    return ConversationContext(
        scenario="restaurant",
        target_register="polite",
        skill_level="beginner",
        learner_text="二人です。",
        learner_text_source="confirmed",
        persona=partner,
        companion=companion_for(SID, partner),
    ).model_copy(update=update)


def test_each_partner_has_a_prompt_of_their_own() -> None:
    """ADR 049: each speaks for themselves, in turns of their own."""
    context = _group()
    partner, friend = context.persona, context.companion
    assert partner and friend and friend.name != partner.name
    prompt = system_prompt(context)
    assert f"You are {partner.name}" in prompt and "came along with them" in prompt
    assert f"Never write {friend.name}'s lines" in prompt and "：…」" not in prompt
    staff = "You are a member of staff at a restaurant"
    assert staff in prompt
    theirs = system_prompt(as_speaker(context, True))
    assert f"You are {friend.name}" in theirs and f"Never write {partner.name}'s lines" in theirs
    assert staff not in theirs and "came along with them" in theirs
    assert "Group scene" not in system_prompt(context.model_copy(update={"companion": None}))


def test_each_sees_the_others_lines_marked() -> None:
    partner, friend = _group().persona, _group().companion
    assert partner and friend
    history = (
        ConversationTurn(speaker="assistant", text="いらっしゃいませ。"),
        ConversationTurn(speaker="learner", text="二人です。"),
        ConversationTurn(speaker="assistant", text="窓側がいいな。", by_second=True),
    )
    context = _group(history=history, learner_text="窓側でお願いします。")
    mine = [(m["role"], m["content"]) for m in build_messages(context)[1:]]
    assert mine == [
        ("assistant", "いらっしゃいませ。"),
        ("user", f"[Learner] 二人です。\n[{friend.name}] 窓側がいいな。\n[Learner] 窓側でお願いします。"),
    ]
    theirs = [(m["role"], m["content"]) for m in build_messages(as_speaker(context, True))[1:]]
    assert theirs == [
        ("user", f"[{partner.name}] いらっしゃいませ。\n[Learner] 二人です。"),
        ("assistant", "窓側がいいな。"),
        ("user", "[Learner] 窓側でお願いします。"),
    ]
    chime = build_messages(as_speaker(context, True).model_copy(update={"reacting": True, "chime": True}))
    assert chime[-1]["content"].endswith(chime_note(partner.name))


def test_each_knows_what_was_said_to_the_learner() -> None:
    """A line said to the learner is marked so: the other partner must not answer or take it."""
    partner, friend = _group().persona, _group().companion
    assert partner and friend
    history = (
        ConversationTurn(speaker="learner", text="疲れた。"),
        ConversationTurn(speaker="assistant", text="これ、飲んで。", to_learner=True),
    )
    context = as_speaker(_group(history=history), True).model_copy(
        update={"reacting": True, "chime": True, "chime_to_learner": True}
    )
    messages = build_messages(context)
    assert f"[{partner.name} to the learner] これ、飲んで。" in messages[-1]["content"]
    assert "not to you" in chime_note(partner.name, to_learner=True)
    assert "not to you" not in chime_note(partner.name)
    assert messages[-1]["content"].endswith(chime_note(partner.name, to_learner=True))


def test_a_line_is_only_the_speakers_own() -> None:
    assert own_line("美咲：いいね！", "美咲", "健太") == "いいね！"
    assert own_line("[美咲] いいね！\n健太：だろ？", "美咲", "健太") == "いいね！"
    assert own_line("いいね！\n[Learner] うん", "美咲", "健太") == "いいね！"
    assert own_line("健太：だろ？", "美咲", "健太") == ""


def test_whoever_is_named_answers_else_whoever_spoke_last() -> None:
    context = _group()
    partner, friend = context.persona, context.companion
    assert partner and friend
    assert not second_speaks(context, "こんにちは。")
    assert second_speaks(context, f"{friend.name}さんはどう？")
    assert not second_speaks(context, f"{partner.name}さん、{friend.name}さんはどう？")  # both: last
    last = (ConversationTurn(speaker="assistant", text="うん。", by_second=True),)
    assert second_speaks(context.model_copy(update={"history": last}), "そうなの？")
    assert not second_speaks(context.model_copy(update={"history": last}), f"{partner.name}は？")


class Chatty(FakeConversationModel):
    """Answers as whoever speaks; answers the other partner with ``chimes`` in turn."""

    def __init__(self, chimes: list[str]) -> None:
        super().__init__("chatty")
        self.chimes = chimes

    async def generate(self, context: Context) -> ConversationReply:
        reply = await super().generate(context)
        assert context.persona is not None
        if context.chime:
            text = self.chimes.pop(0) if self.chimes else "（待つ）"
        else:
            text = f"{context.persona.name}です。"
        return reply.model_copy(update={"text": text})


class Voiced(FakeSpeechSynthesizer):
    def __init__(self) -> None:
        super().__init__("voiced")
        self.said: list[tuple[str, str]] = []

    async def synthesize(self, text: str, *, voice: str) -> SynthesizedAudio:
        self.said.append((voice, text))
        return await super().synthesize(text, voice=voice)


@pytest.mark.db
async def test_partners_answer_each_other_in_turns_and_voices_of_their_own(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    """ADR 049: the reply, then the other partner may answer it, and the first answer back, each a
    turn of its own in its speaker's voice; then it is the learner's turn again."""
    r = await api.post(
        "/api/v1/sessions",
        json={"scenario": "free_conversation", "register": "casual", "setup": {"group": True}},
    )
    assert r.status_code == 201 and r.json()["setup"]["group"] is True
    sid = r.json()["id"]
    tts = Voiced()
    ctx = with_providers(job_ctx, conversation=Chatty(["わかる！", "だよね。", "まだ話す？"]), tts=tts)
    await _say(api, sid, "海に行かない？")
    await drain(ctx, "voice")
    turns = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    chimes = [c for c in ctx.providers.conversation.inputs if c.chime]
    assert [c.chime_to_learner for c in chimes] == [True, False]  # the reply was to the learner
    said = [(t["by_second"], t["text"]) for t in turns if t["speaker"] == "assistant"]
    first = said[0][1]
    assert said == [(False, first), (True, "わかる！"), (False, "だよね。")]  # at most 2 in a row
    assert len({v for v, _ in tts.said}) == 2 and all(t["audio"]["status"] == "ready" for t in turns[1:])
    reply, chime = turns[1], turns[2]
    assert (await api.get(f"/api/v1/turns/{reply['id']}/next")).json() == {
        "state": "turn",
        "turn_id": chime["id"],
        "poll_after_ms": None,
    }
    assert (await api.get(f"/api/v1/turns/{turns[0]['id']}/next")).json()["state"] == "turn"
    assert (await api.get(f"/api/v1/turns/{turns[-1]['id']}/next")).json()["state"] == "none"

    # Naming the friend: they answer. A line passed over ends the exchange.
    friend = (await api.get(f"/api/v1/sessions/{sid}/scene")).json()["companion"]["name"]
    ctx = with_providers(job_ctx, conversation=Chatty([]), tts=tts)
    await _say(api, sid, f"{friend}はどう？")
    await drain(ctx, "voice")
    turns = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    assert turns[-1]["by_second"] and turns[-1]["text"] == f"{friend}です。"
    assert turns[-2]["speaker"] == "learner"
    assert (await api.get(f"/api/v1/turns/{turns[-1]['id']}/next")).json()["state"] == "none"


@pytest.mark.db
async def test_the_learner_speaking_first_ends_the_partners_exchange(
    api: httpx.AsyncClient, job_ctx: Any
) -> None:
    r = await api.post("/api/v1/sessions", json={"scenario": "free_conversation", "setup": {"group": True}})
    sid = r.json()["id"]
    ctx = with_providers(job_ctx, conversation=Chatty(["わかる！"]))
    await _say(api, sid, "海に行かない？")
    # Only the reply job: the other partner's job waits while the learner speaks again.
    from app.jobs.runner import process_one

    while (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"][-1]["speaker"] != "assistant":
        assert await process_one(ctx, lane="voice", owner="test")
    reply = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"][-1]
    assert (await api.get(f"/api/v1/turns/{reply['id']}/next")).json()["state"] == "thinking"
    await _say(api, sid, "やっぱり山にしよう。")
    await drain(ctx, "voice")
    texts = [t["text"] for t in (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]]
    assert texts[:3] == ["海に行かない？", reply["text"], "やっぱり山にしよう。"]  # nothing between


@pytest.mark.db
async def test_a_new_reply_takes_the_old_ones_answers_with_it(api: httpx.AsyncClient, job_ctx: Any) -> None:
    r = await api.post("/api/v1/sessions", json={"scenario": "free_conversation", "setup": {"group": True}})
    sid = r.json()["id"]
    ctx = with_providers(job_ctx, conversation=Chatty(["わかる！"]))
    await _say(api, sid, "海に行かない？")
    await drain(ctx, "voice")
    turns = (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]
    learner, reply = turns[-3], turns[-2]
    assert turns[-1]["text"] == "わかる！"
    r = await api.post(
        f"/api/v1/turns/{learner['id']}/regenerate",
        json={"expected_revision_no": learner["revision_no"], "reply_id": reply["id"]},
    )
    assert r.status_code in (200, 202), r.text
    texts = [t["text"] for t in (await api.get(f"/api/v1/sessions/{sid}/turns")).json()["items"]]
    assert "わかる！" not in texts


def test_setup_without_a_group_is_unchanged() -> None:
    assert SessionSetup().group is None and SessionSetup(group=False).group is False


@pytest.mark.db
async def test_the_learner_chooses_the_second_partners_voice(api: httpx.AsyncClient, job_ctx: Any) -> None:
    """ADR 048: offered with the partner's, stored, and used for their lines."""
    setup = {"friend": "My older sister.", "friend_name": "花子"}
    r = await api.post("/api/v1/sessions", json={"scenario": "free_conversation", "setup": setup})
    sid = r.json()["id"]
    offer = (await api.get(f"/api/v1/sessions/{sid}/voices")).json()
    friend = offer["friend"]
    assert friend["name"] == "花子" and friend["chosen"] is None
    assert friend["suggested"] != offer["suggested"]  # matched among the other voices
    ids = [v["id"] for v in offer["items"]]
    url = f"/api/v1/sessions/{sid}/voice"
    assert (await api.post(url, json={"voice": ids[0], "friend_voice": "nobody"})).status_code == 422
    # The learner may even give both the same voice; the choice is theirs.
    assert (await api.post(url, json={"voice": ids[0], "friend_voice": ids[0]})).status_code == 200
    assert (await api.get(f"/api/v1/sessions/{sid}/voices")).json()["friend"]["chosen"] == ids[0]

    tts = Voiced()
    ctx = with_providers(job_ctx, conversation=Chatty(["わかる！"]), tts=tts)
    await _say(api, sid, "海に行かない？")
    await drain(ctx, "voice")
    assert [v for v, _ in tts.said] == [ids[0], ids[0]]  # the reply, and 花子's answer to it

    # One partner: no second voice is offered, and one sent is ignored.
    alone = (await api.post("/api/v1/sessions", json={"scenario": "free_conversation"})).json()["id"]
    assert (await api.get(f"/api/v1/sessions/{alone}/voices")).json()["friend"] is None
    r = await api.post(f"/api/v1/sessions/{alone}/voice", json={"voice": ids[0], "friend_voice": ids[0]})
    assert r.status_code == 200
