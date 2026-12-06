"""Sudachi tokenization into clickable words with furigana (M5; FR-031, FR-073, FR-075; TDD §7).

Offsets are ``[start_cp, end_cp)`` Unicode code points into exactly the text that was given
(Sudachi reports them so for Python strings; checked by tests, including non-BMP characters).

A *word* is what the learner clicks: a content morpheme plus the auxiliaries that inflect it
(食べ + まし + た -> 食べました, looked up as 食べる). Grouping is a display convenience: it does
not claim the group is one dictionary word, and every morpheme is kept in ``parts``.

Furigana is aligned to kanji only (食べ -> 食[た]べ) using the morpheme's reading. If the
reading cannot be aligned with the written kana, the whole morpheme gets the reading; if Sudachi
has no reading (unknown word), no furigana is shown rather than a guess.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from app.providers.jmdict import katakana_to_hiragana

_KANJI = re.compile(r"[㐀-䶿一-鿿豈-﫿々〆ヶ]")
_JAPANESE_READING = re.compile(r"^[ぁ-ゟァ-ヿー]+$")
# Morphemes attached to the preceding content word (inflection), by Sudachi POS level 1.
_ATTACH_POS = {"助動詞"}
_HEAD_POS = {"動詞", "形容詞", "形状詞", "助動詞"}
_NOT_WORDS = {"補助記号", "空白", "記号"}
_lock = threading.Lock()


@dataclass(frozen=True)
class Ruby:
    text: str
    reading: str | None  # hiragana over kanji; None for kana, punctuation and unknown readings


@dataclass(frozen=True)
class Morpheme:
    start_cp: int
    end_cp: int
    surface: str
    lemma: str
    reading: str  # hiragana; "" when unknown
    pos: tuple[str, ...]
    # Shorter units of a long compound (取り扱い説明書 -> 取り扱い, 説明書), which may have
    # dictionary entries when the compound has none. Empty when it does not split.
    components: tuple[tuple[str, str, str], ...] = ()  # (surface, lemma, reading)


@dataclass
class Word:
    start_cp: int
    end_cp: int
    surface: str
    lemma: str
    reading: str
    pos: tuple[str, ...]
    lookup: bool  # worth opening in the dictionary (not punctuation, symbols or spaces)
    ruby: list[Ruby] = field(default_factory=list)
    parts: list[Morpheme] = field(default_factory=list)


@lru_cache(maxsize=1)
def _tokenizer() -> Any:
    from sudachipy import Dictionary  # imported lazily: the dictionary takes ~100 ms to load

    return Dictionary(dict="core").tokenizer()


def morphemes(text: str) -> list[Morpheme]:
    from sudachipy import SplitMode

    with _lock:  # one shared tokenizer; tokenizing a reply takes well under a millisecond
        tokens = list(_tokenizer().tokenize(text, SplitMode.C))
    out = []
    for m in tokens:
        reading = m.reading_form()
        with _lock:
            short = list(m.split(SplitMode.A)) if m.end() - m.begin() > 1 else []
        out.append(
            Morpheme(
                start_cp=m.begin(),
                end_cp=m.end(),
                surface=m.surface(),
                lemma=m.dictionary_form(),
                reading=_hiragana_reading(reading),
                pos=tuple(p for p in m.part_of_speech() if p != "*"),
                components=tuple(
                    (s.surface(), s.dictionary_form(), _hiragana_reading(s.reading_form())) for s in short
                )
                if len(short) > 1
                else (),
            )
        )
    return out


def _hiragana_reading(reading: str) -> str:
    return katakana_to_hiragana(reading) if _JAPANESE_READING.match(reading) else ""


def furigana(surface: str, reading: str) -> list[Ruby]:
    """Ruby segments for one morpheme: readings only over its kanji runs."""
    if not _KANJI.search(surface):
        return [Ruby(surface, None)]
    if not reading:
        return [Ruby(surface, None)]
    runs = [
        (m.group(0), bool(_KANJI.match(m.group(0))))
        for m in re.finditer(rf"{_KANJI.pattern}+|(?:(?!{_KANJI.pattern}).)+", surface)
    ]
    pattern = "".join(
        "(.+?)" if is_kanji else f"({re.escape(katakana_to_hiragana(run))})" for run, is_kanji in runs
    )
    match = re.fullmatch(pattern, reading)
    if match is None:
        return [Ruby(surface, reading)]
    return [Ruby(run, match.group(i + 1) if is_kanji else None) for i, (run, is_kanji) in enumerate(runs)]


def words(text: str) -> list[Word]:
    out: list[Word] = []
    for m in morphemes(text):
        head = out[-1] if out else None
        attaches = (
            head is not None
            and m.pos[:1]
            and m.pos[0] in _ATTACH_POS
            and head.parts[-1].pos[:1]
            and head.parts[-1].pos[0] in _HEAD_POS
            and head.end_cp == m.start_cp
        )
        if attaches and head is not None:
            head.end_cp = m.end_cp
            head.surface += m.surface
            head.reading += m.reading
            head.ruby += furigana(m.surface, m.reading)
            head.parts.append(m)
            continue
        out.append(
            Word(
                start_cp=m.start_cp,
                end_cp=m.end_cp,
                surface=m.surface,
                lemma=m.lemma,
                reading=m.reading,
                pos=m.pos,
                lookup=bool(m.pos) and m.pos[0] not in _NOT_WORDS and bool(m.surface.strip()),
                ruby=furigana(m.surface, m.reading),
                parts=[m],
            )
        )
    return out
