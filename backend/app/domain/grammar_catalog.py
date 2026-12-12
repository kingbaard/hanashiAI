"""The curated grammar points learners can save and drill (ADR 033; FR-062).

A small, fixed catalogue written by hand: each point has an explanation and one example. Points
that the rule-based detector knows (``app.analysis.grammar_patterns``) carry its pattern, so a
drill's model answer can be checked to really use the point; the others cannot be checked that
way. The model may only choose points from here, never invent one.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.analysis.grammar_patterns import PATTERNS, Pattern

CATALOG_VERSION = "grammar-catalog-1"


@dataclass(frozen=True)
class GrammarPoint:
    id: str
    label: str
    label_ja: str
    explanation: str
    example: str
    example_en: str
    pattern: Pattern | None = None  # the detector's pattern, when it has one


_DETECTED = {p.id: p for p in PATTERNS}

_EXAMPLES: dict[str, tuple[str, str]] = {
    "masu-past": ("昨日、映画を見ました。", "I watched a film yesterday."),
    "masen-ka": ("一緒に昼ご飯を食べませんか。", "Would you like to have lunch together?"),
    "masen": ("私はお酒を飲みません。", "I don't drink alcohol."),
    "mashou": ("駅で会いましょう。", "Let's meet at the station."),
    "tai": ("日本に行きたいです。", "I want to go to Japan."),
    "te-iru": ("今、本を読んでいます。", "I'm reading a book now."),
    "te-kudasai": ("ここに名前を書いてください。", "Please write your name here."),
    "te-mo-ii": ("写真を撮ってもいいですか。", "May I take a photo?"),
    "ta-koto-ga-aru": ("富士山に登ったことがあります。", "I have climbed Mount Fuji."),
    "koto-ga-dekiru": ("私は泳ぐことができます。", "I can swim."),
    "nakereba-naranai": ("明日は早く起きなければなりません。", "I have to get up early tomorrow."),
    "to-omou": ("明日は雨が降ると思います。", "I think it will rain tomorrow."),
    "kara-reason": ("時間がないから、タクシーで行きます。", "I have no time, so I'll go by taxi."),
    "kedo": ("高いけど、おいしいです。", "It's expensive, but it's tasty."),
    "yori": ("東京は大阪より大きいです。", "Tokyo is bigger than Osaka."),
    "deshou": ("明日は晴れるでしょう。", "It will probably be sunny tomorrow."),
    "adj-past": ("昨日はとても寒かったです。", "It was very cold yesterday."),
}

_MORE: tuple[GrammarPoint, ...] = (
    GrammarPoint(
        "ni-vs-de-place",
        "に or で for places",
        "場所の「に」と「で」",
        "に marks where something exists or where you live (いる, ある, 住む); "
        "で marks where an action happens.",
        "東京に住んでいて、大学で勉強しています。",
        "I live in Tokyo and study at a university.",
    ),
    GrammarPoint(
        "wa-vs-ga",
        "は or が",
        "「は」と「が」",
        "は marks the topic (what you are talking about); が marks the subject, often new information or "
        "the answer to a question word.",
        "誰が来ましたか。――田中さんが来ました。",
        "Who came? — Tanaka came.",
    ),
    GrammarPoint(
        "o-object",
        "を for the object",
        "目的語の「を」",
        "を marks the direct object of an action verb: what is eaten, read, bought.",
        "毎朝コーヒーを飲みます。",
        "I drink coffee every morning.",
    ),
    GrammarPoint(
        "giving-receiving",
        "Giving and receiving",
        "あげる・くれる・もらう",
        "あげる: someone gives to someone other than me; くれる: someone gives to me or my side; "
        "もらう: I (or the subject) receive.",
        "友達が私に本をくれました。",
        "My friend gave me a book.",
    ),
    GrammarPoint(
        "te-kara",
        "After doing",
        "～てから",
        "て form + から: after doing A, (then) B.",
        "宿題をしてから、テレビを見ます。",
        "I'll watch TV after doing my homework.",
    ),
    GrammarPoint(
        "nagara",
        "While doing",
        "～ながら",
        "Verb stem + ながら: doing two things at the same time; the main action comes last.",
        "音楽を聞きながら、勉強します。",
        "I study while listening to music.",
    ),
    GrammarPoint(
        "tari-tari",
        "Things like … and …",
        "～たり～たりする",
        "Listing some example actions among others: た form + り, twice, then する.",
        "週末は掃除をしたり、買い物をしたりします。",
        "At weekends I do things like cleaning and shopping.",
    ),
    GrammarPoint(
        "tara",
        "If / when",
        "～たら",
        "た form + ら: if or when A happens, B.",
        "駅に着いたら、電話してください。",
        "Please call me when you get to the station.",
    ),
    GrammarPoint(
        "node",
        "Because (softer)",
        "～ので",
        "Clause + ので: because …; softer and more polite-sounding than から. "
        "な-adjectives and nouns take なので.",
        "雨なので、家にいます。",
        "Because it's raining, I'm staying home.",
    ),
    GrammarPoint(
        "sugiru",
        "Too much",
        "～すぎる",
        "Verb stem or adjective stem + すぎる: to do too much, or to be too ….",
        "昨日は食べすぎました。",
        "I ate too much yesterday.",
    ),
    GrammarPoint(
        "tsumori",
        "Intending to",
        "～つもり",
        "Dictionary form + つもりです: I intend to ….",
        "来年、日本に留学するつもりです。",
        "I intend to study in Japan next year.",
    ),
    GrammarPoint(
        "kamoshirenai",
        "Might",
        "～かもしれない",
        "Plain form + かもしれない (polite かもしれません): it might …, maybe.",
        "午後は雨が降るかもしれません。",
        "It might rain this afternoon.",
    ),
    GrammarPoint(
        "sou-appearance",
        "Looks like",
        "～そう（様子）",
        "Adjective stem or verb stem + そう: it looks …, it seems about to ….",
        "このケーキはおいしそうですね。",
        "This cake looks delicious.",
    ),
    GrammarPoint(
        "potential",
        "Can (potential form)",
        "可能形",
        "Potential form: 食べる → 食べられる, 書く → 書ける, する → できる, 来る → 来られる. The object "
        "often takes が.",
        "漢字が少し読めます。",
        "I can read a little kanji.",
    ),
    GrammarPoint(
        "mae-ni-ato-de",
        "Before and after",
        "～前に・～後で",
        "Dictionary form + 前に: before doing; た form + 後で: after doing. "
        "With nouns: 食事の前に, 授業の後で.",
        "寝る前に、歯を磨きます。",
        "I brush my teeth before going to bed.",
    ),
    GrammarPoint(
        "ni-iku",
        "Go to do",
        "～に行く",
        "Verb stem + に + 行く/来る: to go (or come) in order to do something.",
        "デパートへ服を買いに行きました。",
        "I went to the department store to buy clothes.",
    ),
)


def _detected() -> tuple[GrammarPoint, ...]:
    return tuple(
        GrammarPoint(p.id, p.label, p.label_ja, p.explanation, *_EXAMPLES[p.id], pattern=p) for p in PATTERNS
    )


CATALOG: tuple[GrammarPoint, ...] = _detected() + _MORE
BY_ID: dict[str, GrammarPoint] = {g.id: g for g in CATALOG}


def get(point_id: str) -> GrammarPoint | None:
    return BY_ID.get(point_id)
