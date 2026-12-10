"""Speaking-style catalog for the AI conversation partner (ADR 007).

Product content, like the scenario catalog: style IDs are stored on sessions, so existing IDs
must not be renamed. Every style except ``standard`` is spoken by a dedicated LoRA adapter of the
conversation model, configured per deployment (``CONVERSATION_STYLE_MODELS``: style ID → the model
name under which the server serves the adapter). A style without a configured adapter is listed
but cannot be chosen; there is no prompt-only fallback.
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
    # One line for the conversation prompt (the adapter does the real work).
    partner_instruction: str
    # What the reply analyzer must accept in this style (ADR 007).
    analysis_note: str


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
        "Speak as a Japanese business person would at work, with appropriate keigo and set phrases.",
        "The learner is practising business Japanese: judge register against workplace "
        "expectations (keigo, set phrases such as お世話になっております).",
    ),
    SpeakingStyle(
        "close_friend",
        "Close friend",
        "親しい友達",
        "Your partner talks like a close friend: relaxed, contractions and casual slang.",
        ("casual",),
        "Talk like the learner's close friend: relaxed, with natural contractions and casual words.",
        "The learner is practising talk between close friends: contractions (～ちゃう, ～てる, "
        "じゃん) and casual words are appropriate here, not register errors.",
    ),
)

STYLES_BY_ID: dict[str, SpeakingStyle] = {s.id: s for s in STYLES}
