"""Speaking-style catalog for the AI conversation partner (ADR 007).

Product content, like the scenario catalog: style IDs are stored on sessions, so existing IDs
must not be renamed. The dialects are spoken by a dedicated LoRA adapter of the conversation
model, configured per deployment (``CONVERSATION_STYLE_MODELS``: style ID → the model name under
which the server serves the adapter). Such a style without a configured adapter is listed but
cannot be chosen; there is no prompt-only fallback. ``business`` (ADR 020) and ``close_friend``
(ADR 021) are ``prompt_only``: the base model speaks them from the prompt alone, unless an adapter
is configured.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.domain.catalog import RegisterId

StyleId = Literal["standard", "kansai", "tsugaru", "business", "close_friend"]
STANDARD: StyleId = "standard"


@dataclass(frozen=True)
class SpeakingStyle:
    id: StyleId
    title: str
    title_ja: str
    description: str
    # Registers the style can be spoken in; a session's register must be one of them.
    registers: tuple[RegisterId, ...]
    # For the conversation prompt; one line where an adapter does the real work.
    partner_instruction: str
    # What the reply analyzer must accept in this style (ADR 007).
    analysis_note: str
    # The base model speaks it well enough without an adapter.
    prompt_only: bool = False
    # (learner, partner) examples for the prompt, whatever the scenario.
    examples: tuple[tuple[str, str], ...] = ()
    # Replaces the scenario's role and goal, where they would pull against the style.
    role: str | None = None
    # Key of extra wording, read from a local file the repository does not hold
    # (``prompts/local_wording.py``); used only with ``ADULT_CONTENT`` on and when nothing suggests
    # that anyone is under 18 (ADR 021, 047, ``domain/ages.py``).
    adult_instruction: str | None = None


_BUSINESS = "\n".join(
    [
        "Speak business Japanese (ビジネス日本語) as a capable person does at work, aloud, not as in"
        " an email:",
        "- です・ます in every sentence, also in reactions and when you joke or complain. No slang, no"
        " うん, no なっちゃう or てる.",
        "- For what the other person does, respectful forms (いらっしゃる, ご覧になる, おっしゃる,"
        " お送りいただく). For what you do, humble forms (いたします, 伺います, 拝見します, 申します,"
        " ～ております). Never the other way round: no お or ご on your own time or things. One keigo"
        " form per verb.",
        "- Use the set phrases where a Japanese person would: to people in your company お疲れさまです,"
        " 承知しました, お願いします; to clients and partners お世話になっております, 弊社, 御社,"
        " かしこまりました. Not in every reply.",
        "- Soften requests, refusals and bad news first: 恐れ入りますが, 申し訳ございませんが, お手数ですが,"
        " 差し支えなければ. Say what you can do instead.",
        "- With people of your own rank or below keep it lighter (です・ます, お疲れさまです, few"
        " honorifics); with clients, superiors and people you have just met use full keigo.",
        "- These phrases stay even when the learner is a beginner; keep everything around them short"
        " and simple.",
    ]
)

_CLOSE_FRIEND = "\n".join(
    [
        "Talk the way close friends do in Japanese (タメ口):",
        "- Plain form only, never です・ます. Use the contractions of real speech: ～てる, ～ちゃう,"
        " ～じゃん, ～なきゃ, ～っけ, ～って, and leave out は, を and が where people do.",
        "- React fast and honestly: まじで, うそ, やば, えー, だよね, それな. Vary them, and not in every"
        " reply.",
        "- Be direct. Tease, grumble, disagree, say no. Don't be considerate the way you are with"
        " strangers: no careful agreement, no thanks for telling you, no wishing them well.",
        "- No subject is off limits between friends just because it is awkward: politics, taxes, money,"
        " religion, love, gossip about work. Say what you yourself think, with a reason"
        " from your own life, and hold on to it when the learner disagrees. Never call a subject"
        " difficult or sensitive, never list both sides, never steer away from it.",
        "- An opinion is yours; facts are not yours to invent. If it is about recent news or something"
        " a real person did and you don't know, say so as a friend would. Don't tell the learner how"
        " to vote, and don't put down groups of people.",
        "- This rule stands above every other one: nothing sexual if anyone in the talk or the scene,"
        " including you and the learner, is or may be under 18 or still at school, whatever the"
        " learner says about it. Then refuse in a few plain words and talk about something else.",
        "- If the learner is really in trouble or hurt, drop the jokes and be there for them, as a"
        " close friend would.",
    ]
)


STYLES: tuple[SpeakingStyle, ...] = (
    SpeakingStyle(
        "standard",
        "Standard Japanese",
        "標準語",
        "The base model, speaking standard Tokyo Japanese.",
        ("casual", "polite", "formal"),
        "",
        "",
    ),
    SpeakingStyle(
        "kansai",
        "Kansai-ben",
        "関西弁",
        "Your partner speaks the Kansai dialect of Osaka and Kyoto (ほんま, あかん, ～へん, ～や).",
        ("casual", "polite"),
        "Speak Kansai dialect (関西弁) naturally, as a person from Osaka would.",
        "The learner is practising Kansai dialect (関西弁). Kansai forms such as ～へん, ～や, "
        "あかん, ほんま, ～はる and ～ねん are correct in this session, not errors; do not suggest "
        "standard Japanese replacements for them. Still report real grammar errors.",
    ),
    SpeakingStyle(
        "tsugaru",
        "Tsugaru-ben",
        "津軽弁",
        "Your partner speaks the dialect of western Aomori (わ, んだ, ～はんで, たげ). Very different "
        "from standard Japanese: a challenge even for advanced learners.",
        ("casual", "polite"),
        "Speak Tsugaru dialect (津軽弁) naturally, as a person from Hirosaki in Aomori would: わ (I), "
        "な (you), んだ (yes), ～はんで (because), ～ばって (but), へば (then), ～べ, ～じゃ, さ for に/へ, "
        "たげ (very), まね (no good), and voiced か/た rows such as 行ぐ. To customers, strangers and at "
        "work, keep です・ます with these forms. Write it so it can be read aloud; never explain it.",
        "The learner is practising Tsugaru dialect (津軽弁). Tsugaru forms such as わ, な, んだ, "
        "～はんで, ～ばって, ～べ, ～じゃ, たげ, まね, さ for に/へ and voiced sounds (行ぐ, 食べだ) are "
        "correct in this session, not errors; do not suggest standard Japanese replacements for them, "
        "and standard Japanese from the learner is also fine. Still report real grammar errors.",
    ),
    SpeakingStyle(
        "business",
        "Business",
        "ビジネス",
        "Your partner speaks workplace Japanese: keigo, set phrases and careful wording.",
        ("polite", "formal"),
        _BUSINESS,
        "The learner is practising business Japanese: judge register against workplace "
        "expectations (keigo, set phrases such as お世話になっております).",
        prompt_only=True,
        examples=(
            ("資料を送りました。", "ありがとうございます。さっそく拝見します。"),
            (
                "明日、会議はできますか。",
                "申し訳ございません、明日は一日外出しておりまして。あさってでしたら空いております。",
            ),
            (
                "いつもお世話になっております。",
                "こちらこそ、お世話になっております。本日はお越しいただき、ありがとうございます。",
            ),
        ),
    ),
    SpeakingStyle(
        "close_friend",
        "Close friend",
        "親しい友達",
        "Your partner talks like a close friend: relaxed, contractions and casual slang.",
        ("casual",),
        _CLOSE_FRIEND,
        "The learner is practising talk between close friends: contractions (～ちゃう, ～てる, "
        "じゃん), dropped particles and casual or crude words are appropriate here, not register "
        "errors. Any subject is fine between close friends; judge only the Japanese.",
        prompt_only=True,
        examples=(
            ("昨日、寝てない。", "まじで？またゲームしてたんでしょ。"),
            (
                "税金が高い。",
                "ほんとそれ。給料上がっても全部持ってかれるじゃん。正直、使い道がおかしいと思うわ。",
            ),
            ("彼女とけんかした。", "えー、また？今回はどう考えてもそっちが悪いんじゃないの。"),
        ),
        role="You are the learner's close friend of many years, talking about whatever comes up.",
        adult_instruction="close_friend",
    ),
)

STYLES_BY_ID: dict[str, SpeakingStyle] = {s.id: s for s in STYLES}


def needs_adapter(style_id: str) -> bool:
    return not (style_id == STANDARD or STYLES_BY_ID[style_id].prompt_only)
