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


def may_involve_minor(texts: Iterable[str | None]) -> bool:
    return any(t and _MINOR.search(unicodedata.normalize("NFKC", t)) for t in texts)
