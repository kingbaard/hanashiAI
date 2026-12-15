"""Could anyone in a conversation be under 18, or still at school? (ADR 021)

Deliberately broad: a hit only means the partner is not given the adult part of its speaking
style, so a wrong hit costs little and a miss costs a lot. It reads words, not intentions, so the
rule is also in the prompt.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

_MINOR = re.compile(
    r"""
    (?<!\d)(?:\d|1[0-7])\s*(?:歳|才|さい|-?\s?years?|yrs?|y/?o(?![a-z]))
    | (?<![a-z])(?:i'?m|am|is|are|she'?s|he'?s|aged?|turned|turning)\s+(?:\d|1[0-7])(?!\d|\s*[:%時分個本月])
    | (?<![二三四五六七八九])十[一二三四五六七]?[歳才]
    | (?<![十〇])[一二三四五六七八九][歳才]
    | じゅう(?:いち|に|さん|よん|ご|ろく|なな|しち)?さい | じゅっさい
    | 未成年 | 成人して(?:い)?な | 小学 | 中学 | 高校 | [中高][1-3一二三] | 女子高 | 男子高
    | 生徒 | 児童 | 幼 | 子供 | 子ども | こども | 学校 | 教室 | 放課後 | 制服 | 同級生 | クラスメ
    | セブンティーン | ティーン | ロリ | ショタ | (?<![a-z])j[kc](?![a-z])
    | (?<![a-z])(?:under[\s-]?age|minors?|teen[a-z]*|child[a-z]*|kids?|pre-?teen[a-z]*|schools?|school[a-z]+
        |high-?school[a-z]*|students?|pupils?|class-?mates?|classrooms?|loli[a-z]*|shota[a-z]*)(?![a-z])
    | (?<![a-z])(?:ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen)(?![a-z])
    """,
    re.VERBOSE | re.IGNORECASE,
)


# Phrases that only describe adults, or an adult's own past, though they contain a word above:
# blanked before the check. A university student persona turned the rule on in every session it
# was in (13 of 67 local sessions, all from "student"). Real signals are untouched: an age under
# 18, 高校, 生徒, "high school", "classmates" still count.
_ADULT_ONLY = re.compile(
    r"""
    (?<![a-z])(?:university|college|grad(?:uate)?|post-?grad(?:uate)?|ph\.?d|master'?s|doctoral
        |exchange|international|medical|law|nursing|mature|adult)\s+students?(?![a-z])
    | 大学生 | 大学院生 | 院生 | 留学生 | 専門学校生 | 専門学校
    | (?:子供|子ども|こども)(?:の|だった)?(?:頃|ころ|時|とき|時代)
    | (?<![a-z])(?:when\s+i\s+was\s+a|as\s+a)\s+(?:kid|child)(?![a-z])
    | (?<![a-z])childhood(?![a-z])
    | 幼なじみ | 幼馴染 | 幼い頃 | 幼いころ
    | (?:料理|英会話|ヨガ|ダンス|音楽|ピアノ|書道|陶芸|ギター|絵画|料理の)教室
    | (?<![a-z])ten\s+(?:minutes?|hours?|days?|weeks?|months?|years?|yen|dollars?|people|times
        |percent)(?![a-z])
    """,
    re.VERBOSE | re.IGNORECASE,
)


def may_involve_minor(texts: Iterable[str | None]) -> bool:
    def hit(text: str) -> bool:
        plain = _ADULT_ONLY.sub(" ", unicodedata.normalize("NFKC", text))
        return _MINOR.search(plain) is not None

    return any(t and hit(t) for t in texts)
