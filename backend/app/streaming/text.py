"""Incremental text processing for streamed LLM replies (ADR 005 slice 2).

Both classes are fed arbitrary text deltas (token boundaries can fall anywhere, including
inside a tag or between a sentence terminator and its closing bracket) and are flushed at the end.
"""

from __future__ import annotations

import re

# Sentence-final punctuation, optionally followed by closing brackets/quotes.
_TERMINATORS = "。！？!?…"
_CLOSERS = "」』）)】〕”’"
_SENTENCE_END = re.compile(rf"[{_TERMINATORS}]+[{_CLOSERS}]*|\n+")
_SOFT_BREAK = "、，,"

THINK_OPEN, THINK_CLOSE = "<think>", "</think>"


class SentenceSplitter:
    """Cuts a streamed Japanese reply into speakable sentences.

    A sentence is emitted once its terminator is followed by any other character (so 「…。」
    keeps its closing bracket). A run-on sentence longer than ``max_chars`` is cut at its last
    soft break (、) so the first audio does not wait for a very long sentence.
    """

    def __init__(self, *, max_chars: int = 60) -> None:
        self._buffer = ""
        self._max_chars = max_chars

    def feed(self, delta: str) -> list[str]:
        self._buffer += delta
        out: list[str] = []
        while True:
            match = _SENTENCE_END.search(self._buffer)
            sentence_length = match.end() if match is not None else len(self._buffer)
            if sentence_length > self._max_chars:
                # Same cut point however the text was split into deltas: the last soft break
                # within the first max_chars characters.
                cut = max(self._buffer.rfind(c, 0, self._max_chars) for c in _SOFT_BREAK)
                if cut > 0:
                    out.append(self._buffer[: cut + 1])
                    self._buffer = self._buffer[cut + 1 :]
                    continue
            # Wait for a following character: the next delta may add more closers/terminators.
            if match is not None and match.end() < len(self._buffer):
                out.append(self._buffer[: match.end()])
                self._buffer = self._buffer[match.end() :]
                continue
            break
        return [s for s in (part.strip() for part in out) if s]

    def flush(self) -> list[str]:
        rest, self._buffer = self._buffer.strip(), ""
        return [rest] if rest else []


class ThinkFilter:
    """Removes ``<think>…</think>`` blocks (reasoning models) from a stream of deltas."""

    def __init__(self) -> None:
        self._pending = ""
        self._inside = False

    def feed(self, delta: str) -> str:
        self._pending += delta
        out: list[str] = []
        while self._pending:
            tag = THINK_CLOSE if self._inside else THINK_OPEN
            index = self._pending.find(tag)
            if index >= 0:
                if not self._inside:
                    out.append(self._pending[:index])
                self._pending = self._pending[index + len(tag) :]
                self._inside = not self._inside
                continue
            # Keep a possible partial tag at the end for the next delta.
            keep = _partial_suffix(self._pending, tag)
            if not self._inside:
                out.append(self._pending[: len(self._pending) - keep])
            self._pending = self._pending[len(self._pending) - keep :]
            break
        return "".join(out)

    def flush(self) -> str:
        rest, self._pending = ("" if self._inside else self._pending), ""
        return rest


def _partial_suffix(text: str, tag: str) -> int:
    """Length of the longest suffix of ``text`` that is a proper prefix of ``tag``."""
    for length in range(min(len(tag) - 1, len(text)), 0, -1):
        if tag.startswith(text[-length:]):
            return length
    return 0
