"""Ideas for a story, for a learner who cannot think of one (ADR 036). Product content: things
most people have a small story about, answerable at any level."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StoryPrompt:
    en: str
    ja: str


STORY_PROMPTS: tuple[StoryPrompt, ...] = (
    StoryPrompt("A time you got lost", "道に迷ったときのこと"),
    StoryPrompt("The best meal you have ever had", "今まで食べた中で一番おいしかったもの"),
    StoryPrompt("A trip you will never forget", "忘れられない旅行"),
    StoryPrompt("A funny mistake you made", "やってしまったおもしろい失敗"),
    StoryPrompt("How you met a good friend", "仲のいい友達と出会ったきっかけ"),
    StoryPrompt("Your first day at a new school or job", "新しい学校や仕事の初日"),
    StoryPrompt("A time something went wrong on a journey", "移動中にトラブルがあったときのこと"),
    StoryPrompt("A present you were very happy to get", "もらってすごくうれしかったプレゼント"),
    StoryPrompt("A time you were really surprised", "本当にびっくりしたこと"),
    StoryPrompt("Something you lost, and whether you found it", "なくしたもの、そして見つかったかどうか"),
    StoryPrompt("A time you helped someone, or someone helped you", "人を助けた、または助けてもらったこと"),
    StoryPrompt("A day when the weather changed your plans", "天気のせいで予定が変わった日"),
    StoryPrompt("A memory from when you were a child", "子どものころの思い出"),
    StoryPrompt("A time you tried something for the first time", "初めて何かに挑戦したときのこと"),
    StoryPrompt("A pet or animal you remember", "思い出に残っているペットや動物"),
    StoryPrompt("A concert, game or event you went to", "行ったライブや試合、イベント"),
    StoryPrompt("A time you were late, and what happened", "遅刻したときのこと"),
    StoryPrompt("The worst weather you have been out in", "今までで一番ひどい天気の日"),
    StoryPrompt("Something that made you laugh recently", "最近笑ったこと"),
    StoryPrompt("A time you cooked something, and how it went", "料理をしたときのこと"),
    StoryPrompt("A festival or holiday you remember", "思い出に残っているお祭りや休日"),
    StoryPrompt("A time you were scared", "こわかったこと"),
    StoryPrompt("How you started learning Japanese", "日本語を勉強し始めたきっかけ"),
    StoryPrompt("A small thing that went well this week", "今週うまくいった小さなこと"),
    StoryPrompt("A time you met someone famous, or almost did", "有名人に会った、または会いかけたこと"),
    StoryPrompt("A movie or book that changed how you think", "考え方が変わった映画や本"),
    StoryPrompt("A time technology let you down", "機械やスマホに困らされたこと"),
    StoryPrompt("The best day of a recent holiday", "最近の休みで一番楽しかった日"),
    StoryPrompt("A time you had to make a quick decision", "とっさに決めなければならなかったこと"),
    StoryPrompt("A place you would like to go back to, and why", "また行きたい場所とその理由"),
)
