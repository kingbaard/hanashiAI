"""Written laughter in AI replies: 「（笑）」「笑」「w」 are marks, not words.

The transcript keeps what the model wrote; only the text sent to speech synthesis changes, because
a synthesizer reads 笑 as "warai" and w as "double-u". ``frontend/src/features/conversation/
laughter.ts`` recognizes the same marks for the robot: change both together.
"""

from __future__ import annotations

import re

LAUGH = "あははっ"

_END = r"(?=[\s。、！？!?…」』）)]|$)"
_MARK = re.compile(
    r"[（(]\s*(?:笑+|爆笑|苦笑|わら|ワラ|[wｗ]+)\s*[）)]"
    # 笑 closing a phrase, but not a word such as 爆笑 or 苦笑 (笑う and 笑顔 do not end there).
    rf"|(?<![爆苦微失談冷嘲大])笑+{_END}"
    # Net slang w: not part of a Latin word (Wi-Fi, www.example.jp).
    rf"|(?<![A-Za-z0-9.])[wｗ]+{_END}"
    r"|[😂🤣]+"
)
_WRITTEN_OUT = re.compile(r"[あわが]はは|ははは|ふふ|へへへ|えへへ")
_PAUSES = "。、！？!?…「『（(\n "


def spoken_form(text: str) -> str:
    """``text`` as it should be said: each laughter mark becomes a laugh, or nothing when the
    sentence already laughs in words (あはは…笑)."""
    laughs_already = _WRITTEN_OUT.search(text) is not None

    def say(match: re.Match[str]) -> str:
        if laughs_already:
            return ""
        before, after = text[: match.start()], text[match.end() :]
        lead = "、" if before and before[-1] not in _PAUSES else ""
        tail = "、" if after and after[0] not in "。、！？!?…」』）)\n " else ""
        return f"{lead}{LAUGH}{tail}"

    return _MARK.sub(say, text)
