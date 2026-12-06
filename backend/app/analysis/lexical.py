"""Find possibly English-derived words before analysis (M6; FR-064, FR-067, TDD §6.2).

Every katakana or Latin-script word of the learner's text is looked up in the dictionary, and
the analyzer receives the word with exactly what the lookup returned. This is how dictionary
references become checkable: verification later keeps only references to entries and senses
listed here. Being a candidate says nothing about correctness: アプリ and コンビニ are candidates
too, and the policy prompt requires accepting established loanwords.
"""

from __future__ import annotations

import re

from app.providers.protocols import DictionaryProvider
from app.providers.types import LexicalCandidate
from app.text.tokens import words

# Katakana (excluding the lone prolonged-sound mark and middle dot) or Latin letters,
# including full-width forms.
_KATAKANA = re.compile(r"[ァ-ヺㇰ-ㇿｦ-ﾝ]")
_LATIN = re.compile(r"[A-Za-zＡ-Ｚａ-ｚ]")
MAX_CANDIDATES = 20
MAX_ENTRIES = 3  # per word: enough for the analyzer to see competing senses


def is_candidate(surface: str) -> bool:
    return bool(_KATAKANA.search(surface) or _LATIN.search(surface))


def find_candidates(text: str, dictionary: DictionaryProvider) -> tuple[LexicalCandidate, ...]:
    out: list[LexicalCandidate] = []
    for w in words(text):
        if not is_candidate(w.surface):
            continue
        entries = dictionary.lookup(
            surface=w.surface,
            lemma=w.lemma if w.lemma != w.surface else None,
            reading=w.reading or None,
        )
        out.append(
            LexicalCandidate(
                start_cp=w.start_cp,
                end_cp=w.end_cp,
                surface=w.surface,
                lemma=w.lemma,
                reading=w.reading,
                entries=tuple(entries[:MAX_ENTRIES]),
            )
        )
        if len(out) == MAX_CANDIDATES:
            break
    return tuple(out)
