"""Grammar constructions found in a reply by fixed rules over Sudachi morphemes (M7; FR-060, FR-061).

Deterministic and model-free: a pattern is reported only where its morphemes actually occur, so
every shown construction points at a real span of the learner's text. Finding a construction
says only that it was *used*; whether it was used correctly is decided elsewhere (the reply
analysis), and the frontend shows the two together. The catalogue is deliberately small: common
beginner/intermediate patterns whose Sudachi analysis was checked by tests.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.text.tokens import Morpheme

Step = Callable[[Morpheme], bool]


def _pos(m: Morpheme, i: int) -> str:
    return m.pos[i] if len(m.pos) > i else ""


def _form(m: Morpheme) -> str:
    """Conjugation form (活用形), the last POS field for inflecting words; "" otherwise."""
    return m.pos[-1] if m.pos and m.pos[0] in {"動詞", "形容詞", "助動詞"} else ""


# Passive and causative endings conjugate like verbs: 説明さ・れ・まし・た, 完成さ・せ・なけれ・ば.
_VERB_ENDINGS = {"れる", "られる", "せる", "させる"}


def verb(m: Morpheme) -> bool:
    """A verb, or a passive/causative ending that the next step attaches to as it would to one."""
    return _pos(m, 0) == "動詞" or (_pos(m, 0) == "助動詞" and m.lemma in _VERB_ENDINGS)


def adjective(m: Morpheme) -> bool:
    return _pos(m, 0) == "形容詞"


def lemma(*lemmas: str, pos: str | None = None, sub: str | None = None, form: str | None = None) -> Step:
    def step(m: Morpheme) -> bool:
        return (
            m.lemma in lemmas
            and (pos is None or _pos(m, 0) == pos)
            and (sub is None or _pos(m, 1) == sub)
            and (form is None or _form(m).startswith(form))
        )

    return step


TE = lemma("て", "で", pos="助詞", sub="接続助詞")


@dataclass(frozen=True)
class Pattern:
    id: str
    label: str
    label_ja: str
    explanation: str
    steps: tuple[Step, ...]


PATTERNS: tuple[Pattern, ...] = (
    Pattern(
        "masu-past",
        "Polite past",
        "～ました",
        "Polite past tense of a verb (ます form + た).",
        (verb, lemma("ます", form="連用形"), lemma("た")),
    ),
    Pattern(
        "masen-ka",
        "Invitation with ～ませんか",
        "～ませんか",
        "A polite invitation or suggestion: “won't you …?”",
        (verb, lemma("ます", form="未然形"), lemma("ぬ"), lemma("か", sub="終助詞")),
    ),
    Pattern(
        "masen",
        "Polite negative",
        "～ません",
        "Polite negative of a verb.",
        (verb, lemma("ます", form="未然形"), lemma("ぬ")),
    ),
    Pattern(
        "mashou",
        "Let's / shall we",
        "～ましょう",
        "Polite volitional: “let's …” or “shall I …”.",
        (verb, lemma("ます", form="意志推量形")),
    ),
    Pattern("tai", "Want to", "～たい", "Wanting to do something (verb stem + たい).", (verb, lemma("たい"))),
    Pattern(
        "te-iru",
        "Ongoing action or state",
        "～ている",
        "て form + いる: an action in progress or a resulting state.",
        (verb, TE, lemma("いる", pos="動詞")),
    ),
    Pattern(
        "te-kudasai",
        "Polite request",
        "～てください",
        "て form + ください: please do …",
        (verb, TE, lemma("くださる")),
    ),
    Pattern(
        "te-mo-ii",
        "Permission",
        "～てもいい",
        "て form + もいい: it is all right to …; with か, asking permission.",
        (verb, TE, lemma("も", pos="助詞"), lemma("いい", "良い", pos="形容詞")),
    ),
    Pattern(
        "ta-koto-ga-aru",
        "Past experience",
        "～たことがある",
        "Having done something before.",
        (verb, lemma("た"), lemma("こと"), lemma("が", pos="助詞"), lemma("ある", pos="動詞")),
    ),
    Pattern(
        "koto-ga-dekiru",
        "Ability",
        "～ことができる",
        "Dictionary form + ことができる: being able to do something.",
        (verb, lemma("こと"), lemma("が", pos="助詞"), lemma("できる", pos="動詞")),
    ),
    Pattern(
        "nakereba-naranai",
        "Obligation",
        "～なければならない",
        "Having to do something.",
        (verb, lemma("ない", form="仮定形"), lemma("ば", pos="助詞"), lemma("なる", pos="動詞")),
    ),
    Pattern(
        "to-omou",
        "Giving an opinion",
        "～と思う",
        "Quotation と + 思う: “I think that …”.",
        (lemma("と", pos="助詞", sub="格助詞"), lemma("思う")),
    ),
    Pattern(
        "kara-reason",
        "Giving a reason",
        "～から",
        "Clause + から: because …",
        (lemma("から", pos="助詞", sub="接続助詞"),),
    ),
    Pattern(
        "kedo",
        "Contrast",
        "～けど",
        "Clause + けど/けれど: … but …",
        (lemma("けど", "けれど", "けれども", pos="助詞", sub="接続助詞"),),
    ),
    Pattern(
        "yori",
        "Comparison",
        "～より",
        "A は B より …: A is more … than B.",
        (lemma("より", pos="助詞", sub="格助詞"),),
    ),
    Pattern(
        "deshou",
        "Probably",
        "～でしょう",
        "Polite conjecture: probably …, … right?",
        (lemma("です", form="意志推量形"),),
    ),
    Pattern(
        "adj-past",
        "Past of an い-adjective",
        "～かった",
        "い-adjective past: 高い → 高かった.",
        (adjective, lemma("た")),
    ),
)


@dataclass(frozen=True)
class Match:
    pattern: Pattern
    start_cp: int
    end_cp: int
    surface: str


def find_patterns(morphemes: Sequence[Morpheme], patterns: Sequence[Pattern] = PATTERNS) -> list[Match]:
    """Every place each pattern's steps match consecutive morphemes, in text order."""
    out: list[Match] = []
    for pattern in patterns:
        n = len(pattern.steps)
        for i in range(len(morphemes) - n + 1):
            window = morphemes[i : i + n]
            if all(step(m) for step, m in zip(pattern.steps, window, strict=True)):
                # A match starting at a passive/causative ending covers the verb before it too.
                start = i
                while start > 0 and _pos(morphemes[start], 0) == "助動詞" and verb(morphemes[start - 1]):
                    start -= 1
                span = morphemes[start : i + n]
                out.append(
                    Match(
                        pattern,
                        span[0].start_cp,
                        span[-1].end_cp,
                        "".join(m.surface for m in span),
                    )
                )
    return sorted(out, key=lambda m: (m.start_cp, PATTERNS.index(m.pattern)))
