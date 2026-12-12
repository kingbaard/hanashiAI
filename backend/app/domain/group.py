"""Group scenes (ADR 027, experimental): the learner's friend joins the conversation.

One model writes the lines of both characters, each starting with the speaker's name
(「健太：…」); every line is spoken in its speaker's voice. A line without a known name belongs to
whoever spoke last, or to the partner.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# 「健太：」, 「健太さん:」: a name the cast knows, an optional honorific, a colon.
_TAG = re.compile(r"^\s*([^\s：:「」、。]{1,12}?)(?:さん|くん|君|ちゃん)?\s*[：:]\s*")


@dataclass(frozen=True)
class Cast:
    """Who speaks with which voice. ``voice`` is the partner's, also for untagged lines."""

    voice: str
    by_name: dict[str, str] = field(default_factory=dict)

    def split(self, line: str) -> tuple[str | None, str]:
        """The speaker named at the start of ``line``, if the cast knows them, and the words."""
        match = _TAG.match(line)
        if match is None or match.group(1) not in self.by_name:
            return None, line
        return match.group(1), line[match.end() :]


@dataclass
class Voices:
    """Follows a streamed reply sentence by sentence: a sentence without a name continues the
    speaker before it."""

    cast: Cast
    current: str | None = None

    def next(self, sentence: str) -> tuple[str, str]:
        """The voice for ``sentence`` and the words to say (without the name)."""
        name, words = self.cast.split(sentence)
        if name is not None:
            self.current = name
        voice = self.cast.by_name.get(self.current, self.cast.voice) if self.current else self.cast.voice
        return voice, (words.strip() or sentence)


def parts(text: str, cast: Cast) -> list[tuple[str, str]]:
    """A whole reply as (voice, words) per line, for speaking it in one go."""
    follow = Voices(cast)
    return [follow.next(line) for line in text.splitlines() if line.strip()]
